"""Validated, bounded workflow interpreter. Importing this module never opens a desktop."""

import base64
import binascii
import math
import re
import struct
import threading
import time

from hotkeys import parse_hotkey

MAX_STEPS = 300
MAX_DEPTH = 5
MAX_SECONDS = 600
MAX_OPERATIONS = 5000
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_TOTAL = 24 * 1024 * 1024
MAX_PIXELS = 16_000_000
POLL_SECONDS = 0.25
_now = time.monotonic
_PNG_PREFIX = "data:image/png;base64,"
_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_COMMON = {"id", "type", "label", "enabled"}
_FIELDS = {
    "click": {"x", "y", "button"},
    "scroll": {"x", "y", "amount"},
    "text": {"text"},
    "hotkey": {"keys"},
    "wait": {"ms"},
    "image": {"image", "threshold", "timeout", "action"},
    "ocr": {"text", "timeout", "action"},
    "if": {"condition", "then", "else"},
    "repeat": {"count", "steps"},
}


class ValidationError(ValueError):
    """Invalid workflow data. Validation completes before any driver call."""


def _number(value, label, low, high, *, integer=False):
    # JSON parsers can produce NaN, infinity and booleans. Do not coerce them.
    if (type(value) not in (int, float) or (integer and type(value) is not int)
            or (type(value) is float and not math.isfinite(value))
            or not low <= value <= high):
        unit = "整数" if integer else "数字"
        raise ValidationError(f"{label}须为 {low} 至 {high} 的{unit}")
    return value


def _text(value, label, limit):
    if (type(value) is not str or not 1 <= len(value) <= limit or not value.strip()
            or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)):
        raise ValidationError(f"{label}须为 1 至 {limit} 个可显示字符")
    return value


def _boolean(value, label):
    if type(value) is not bool:
        raise ValidationError(f"{label}须为布尔值")
    return value


def _fields(value, label, allowed):
    if type(value) is not dict or any(type(k) is not str or k not in allowed for k in value):
        raise ValidationError(f"{label}格式错误或包含不支持的字段")


def _choice(value, label, choices):
    if type(value) is not str or value not in choices:
        raise ValidationError(f"{label}不是支持的选项")
    return value


def _coordinate(value, axis):
    return _number(value, axis, -100_000, 100_000, integer=True)


def _png_size(url):
    """Check the envelope, dimensions, chunk boundaries and CRCs without opening a decoder."""
    if (type(url) is not str or not url.startswith(_PNG_PREFIX)
            or len(url) > len(_PNG_PREFIX) + 4 * ((MAX_IMAGE_BYTES + 2) // 3)):
        raise ValidationError("须内嵌 PNG 图片，单张最多 8 MiB")
    try:
        data = base64.b64decode(url[len(_PNG_PREFIX):], validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValidationError("PNG 数据编码不正确") from error
    if len(data) > MAX_IMAGE_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("PNG 格式错误或超过 8 MiB")
    view = memoryview(data)
    pos = 8
    image_data = False
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        if end > len(data) or binascii.crc32(view[pos + 4:end - 4]) != int.from_bytes(view[end - 4:end], "big"):
            raise ValidationError("PNG 模板数据已损坏")
        if pos == 8:
            if tag != b"IHDR" or size != 13:
                raise ValidationError("PNG 图片头无效")
            width, height, depth, color, compression, filtering, mode = struct.unpack_from(
                ">IIBBBBB", data, pos + 8)
            if not width or not height or width * height > MAX_PIXELS:
                raise ValidationError("PNG 尺寸错误或超过 1600 万像素")
            if depth not in _DEPTHS.get(color, ()) or compression or filtering or mode > 1:
                raise ValidationError("PNG 图像参数无效")
        elif tag == b"IHDR":
            raise ValidationError("PNG 图片头重复")
        elif tag == b"IDAT" and size:
            image_data = True
        elif tag == b"IEND":
            if image_data and not size and end == len(data):
                return len(data)
            break
        pos = end
    raise ValidationError("PNG 模板缺少图像数据或结束标记")


def validate(flow: dict) -> dict:
    """Build a fresh tree using only known fields, including both arms and disabled steps."""
    _fields(flow, "流程", {"version", "name", "steps"})
    if type(flow.get("version")) is not int or flow["version"] != 2:
        raise ValidationError("仅支持版本 2 的流程")
    name = _text(flow.get("name"), "流程名", 80)
    ids = set()
    image_bytes = 0

    def check_steps(items, depth, path):
        if type(items) is not list or (not items and not depth):
            raise ValidationError(f"{path}须为步骤列表，根流程不可为空")
        if len(ids) + len(items) > MAX_STEPS:
            raise ValidationError(f"流程最多 {MAX_STEPS} 个步骤")
        result = []
        for index, raw in enumerate(items, 1):
            here = f"{path}.{index}"
            try:
                result.append(check_step(raw, depth, here))
            except ValidationError as error:
                if str(error).startswith("步骤."):
                    raise
                raise ValidationError(f"{here} {error}") from error
        return result

    def check_step(raw, depth, path):
        nonlocal image_bytes
        if type(raw) is not dict:
            raise ValidationError("步骤格式错误")
        kind = _choice(raw.get("type"), "动作类型", _FIELDS)
        allowed = _COMMON | _FIELDS[kind]
        if kind == "if":
            condition = _choice(raw.get("condition"), "条件类型", ("image", "ocr"))
            allowed |= {"image", "threshold"} if condition == "image" else {"text"}
        _fields(raw, "步骤", allowed)
        step_id = _text(raw.get("id"), "编号", 64)
        if step_id in ids:
            raise ValidationError("步骤编号重复")
        ids.add(step_id)
        if len(ids) > MAX_STEPS:
            raise ValidationError(f"流程最多 {MAX_STEPS} 个步骤")
        label = raw.get("label", "")
        if type(label) is not str or label:
            _text(label, "步骤名称", 80)
        step = {"id": step_id, "type": kind, "label": label,
                "enabled": _boolean(raw.get("enabled", True), "启用状态")}

        if kind == "click" or kind == "scroll" and ("x" in raw or "y" in raw):
            for axis in ("x", "y"):
                step[axis] = _coordinate(raw.get(axis), axis)
        if kind == "click":
            step["button"] = _choice(raw.get("button", "left"), "鼠标按键", ("left", "right", "double"))
        elif kind == "scroll":
            step["amount"] = _number(raw.get("amount"), "滚轮格数", -20, 20, integer=True)
            if not step["amount"]:
                raise ValidationError("滚轮格数不能为零")
        elif kind == "text":
            value = raw.get("text")
            if (type(value) is not str or not 1 <= len(value) <= 2000
                    or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", value)):
                raise ValidationError("输入内容须为 1 至 2000 字，可包含换行和制表符")
            step["text"] = value
        elif kind == "hotkey":
            try:
                step["keys"] = "+".join(parse_hotkey(raw.get("keys")))
            except ValueError as error:
                raise ValidationError(str(error)) from error
        elif kind == "wait":
            step["ms"] = _number(raw.get("ms"), "等待毫秒数", 0, 60000, integer=True)
        elif kind in ("image", "ocr", "if"):
            target = raw.get("condition", kind)
            if target == "image":
                image_bytes += _png_size(raw.get("image"))
                if image_bytes > MAX_IMAGES_TOTAL:
                    raise ValidationError("流程内图片合计不能超过 24 MiB")
                step["image"] = raw["image"]
                step["threshold"] = _number(raw.get("threshold", 0.85), "匹配阈值", 0.5, 1)
            else:
                step["text"] = _text(raw.get("text"), "查找文字", 200)
            if kind != "if":
                step["timeout"] = _number(raw.get("timeout", 5000), "查找时限", 0, 60000, integer=True)
                step["action"] = _choice(raw.get("action", "click"), "命中动作", ("click", "wait"))
            else:
                step["condition"] = target
        if kind in ("if", "repeat"):
            if depth >= MAX_DEPTH:
                raise ValidationError(f"最多嵌套 {MAX_DEPTH} 层")
            if kind == "repeat":
                step["count"] = _number(raw.get("count"), "重复次数", 1, 100, integer=True)
                step["steps"] = check_steps(raw.get("steps"), depth + 1, path)
            else:
                for branch in ("then", "else"):
                    step[branch] = check_steps(raw.get(branch), depth + 1, f"{path}.{branch}")
        return step

    return {"version": 2, "name": name, "steps": check_steps(flow.get("steps"), 0, "步骤")}


class _Stopped(Exception):
    pass


class _Failure(Exception):
    pass


def _describe(step):
    kind = step["type"]
    if kind == "click":
        button = {"left": "左键单击", "right": "右键单击", "double": "双击"}[step["button"]]
        return f"{button} ({step['x']}, {step['y']})"
    if kind == "scroll":
        return f"滚动 {step['amount']} 格"
    if kind == "wait":
        return f"等待 {step['ms']} 毫秒"
    if kind == "text":
        return f"输入 {len(step['text'])} 个字符"
    if kind == "hotkey":
        return "快捷键 " + step["keys"]
    if kind == "repeat":
        return f"重复 {step['count']} 次"
    target = "图像" if step.get("condition", kind) == "image" else "文字"
    if kind == "if":
        return f"判断是否出现{target}"
    action = "点击" if step["action"] == "click" else "继续"
    return f"查找{target}，命中后{action}，时限 {step['timeout']} 毫秒"


class _Run:
    def __init__(self, driver, emit, stop, preview):
        self.driver = driver
        self.emit = emit
        self.stop = stop
        self.preview = preview
        self.step_id = ""
        self.operations = 0
        self.deadline = _now() + MAX_SECONDS
        self.expired = threading.Event()

    def expire(self):
        # The shared event also interrupts cooperative driver operations.
        if not self.stop.is_set():
            self.expired.set()
            self.stop.set()

    def guard(self):
        if self.expired.is_set() or _now() >= self.deadline:
            raise _Failure("已达到 10 分钟运行上限")
        if self.stop.is_set():
            raise _Stopped

    def log(self, level, message):
        if self.preview:
            message = "【模拟】" + message
        self.emit({"id": self.step_id, "level": level, "message": message})

    def operation(self):
        self.guard()
        if self.operations >= MAX_OPERATIONS:
            raise _Failure(f"已达到 {MAX_OPERATIONS} 次操作上限")
        self.operations += 1

    def wait(self, seconds):
        self.guard()
        if seconds > 0:
            self.stop.wait(max(0, min(seconds, self.deadline - _now())))
        self.guard()

    def find(self, step):
        self.guard()
        if step.get("condition", step["type"]) == "image":
            point = self.driver.find_image(step["image"], step["threshold"])
        else:
            point = self.driver.find_text(step["text"])
        self.guard()
        if point is None:
            return None
        if (type(point) not in (tuple, list) or len(point) != 2
                or any(type(v) is not int or abs(v) > 100_000 for v in point)):
            raise _Failure("识别返回的坐标无效，已停止")
        return point

    def locate(self, step):
        # A zero timeout means one scan, even if the recognizer needs time.
        deadline = _now() + step["timeout"] / 1000
        while True:
            point = self.find(step)
            remaining = deadline - _now()
            if point is not None and (remaining >= 0 or not step["timeout"]):
                if step["action"] == "click":
                    self.operation()
                    self.driver.click(*point, "left")
                return
            if remaining <= 0:
                break
            self.wait(min(remaining, POLL_SECONDS))
            if _now() >= deadline:
                break
            self.operation()
        target = "图片" if step["type"] == "image" else "文字"
        raise _Failure(f"未在 {step['timeout']} 毫秒内找到目标{target}")

    def preview_step(self, step):
        self.log("info", _describe(step))
        if step["type"] == "repeat":
            self.log("info", "仅展示一轮重复内容")
            self.walk(step["steps"])
        elif step["type"] == "if":
            for key, label in (("then", "条件满足"), ("else", "条件不满足")):
                self.step_id = step["id"]
                self.log("info", label + ("（空分支）" if not step[key] else ""))
                self.walk(step[key])

    def execute(self, step):
        self.operation()
        kind = step["type"]
        self.log("info", _describe(step))
        # The UI may request a stop while processing the log notification.
        self.guard()
        if kind == "wait":
            self.wait(step["ms"] / 1000)
        elif kind == "text":
            self.driver.text(step["text"])
        elif kind == "click":
            self.driver.click(step["x"], step["y"], step["button"])
        elif kind == "scroll":
            self.driver.scroll(step["amount"], step.get("x"), step.get("y"))
        elif kind == "hotkey":
            self.driver.hotkey(step["keys"])
        elif kind in ("ocr", "image"):
            self.locate(step)
        elif kind == "if":
            matched = self.find(step) is not None
            self.log("info", "条件满足" if matched else "条件不满足")
            self.walk(step["then" if matched else "else"])
        elif kind == "repeat":
            for _ in range(step["count"]):
                self.guard()
                self.walk(step["steps"])
        self.step_id = step["id"]
        self.guard()
        self.log("success", "步骤完成")

    def walk(self, steps):
        for step in steps:
            self.guard()
            self.step_id = step["id"]
            if not step["enabled"]:
                if not self.preview:
                    self.operation()
                self.log("info", "步骤已禁用，跳过")
            elif self.preview:
                self.preview_step(step)
            else:
                self.execute(step)

    def error(self, exc, capture):
        if self.expired.is_set() or _now() >= self.deadline:
            return "failed", "已达到 10 分钟运行上限"
        if isinstance(exc, _Stopped) or self.stop.is_set():
            return "stopped", "已停止运行"
        if isinstance(exc, _Failure) or getattr(type(exc), "safe_message", False) is True:
            message = str(exc)
        else:
            # Arbitrary exceptions can include user text, local paths, or targets.
            message = f"步骤执行失败（{type(exc).__name__}）"
        if capture and not self.preview:
            try:
                self.guard()
                self.driver.save_failure()
                message += "。已保存失败截图"
            except Exception:
                message += "。未能保存失败截图"
        return "failed", message


def run(flow, driver, emit, stop: threading.Event, *, preview=False, capture_failure=False):
    """Run synchronously. Driver calls must honor the same stop event as the runner."""
    try:
        _boolean(preview, "预览")
        _boolean(capture_failure, "失败截图")
        normalized = validate(flow)
    except ValidationError as exc:
        message = f"流程校验失败，{exc}"
        emit({"id": "", "level": "error", "message": message})
        return {"status": "failed", "message": message}

    state = _Run(None if preview else driver, emit, stop, preview)
    timer = None
    if not preview and not stop.is_set():
        timer = threading.Timer(MAX_SECONDS, state.expire)
        timer.daemon = True
        timer.start()
    try:
        state.walk(normalized["steps"])
        state.guard()
        status = "completed"
        state.step_id = ""
        message = "流程预览完成，未操作桌面" if preview else "流程运行完成"
    except Exception as exc:
        status, message = state.error(exc, capture_failure)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
    state.log({"completed": "success", "stopped": "warning", "failed": "error"}[status], message)
    return {"status": status, "message": message}
