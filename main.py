"""Private stdin/stdout worker for the desktop app. No server or script evaluation."""

import base64
import json
import os
import sys
import threading
from pathlib import Path

import engine
from generator import generate, step

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
FAILURES = os.environ.get("CCC_FAILURES") or str(Path.home() / "ClickClickClick" / "Failures")
MAX_LINE = 42 * 1024 * 1024


def legacy():
    def image(name):
        png = base64.b64encode((ROOT / f"{name.lower()}.png").read_bytes()).decode()
        return step("image", label=f"定位并点击 {name}", threshold=0.8,
                    image="data:image/png;base64," + png)
    return engine.validate({"version": 2, "name": "经典双图点击", "steps": [image("A"), image("B")]})


def self_test():
    """Verify the frozen native dependencies without opening or reading the desktop."""
    from PIL import Image
    from driver import match_image

    legacy()
    for target in ("a.png", "b.png"):
        with Image.open(ROOT / target) as template:
            frame = Image.new("RGB", (template.width + 60, template.height + 40), "#282a36")
            frame.paste(template, (25, 10))
            if match_image(frame, template, .99) != (25 + template.width // 2, 10 + template.height // 2):
                raise RuntimeError("Template match failed")
    print("ClickRunner: Pillow, NumPy, OpenCV and legacy templates OK")


def dispatch(request, stop, emit):
    command = request["command"]
    if command == "validate":
        return engine.validate(request.get("flow"))
    if command == "generate":
        return generate(request.get("prompt"))
    if command == "legacy":
        return legacy()
    if command == "run" and request.get("preview") is True:
        return engine.run(request.get("flow"), None, emit, stop, preview=True)

    import driver
    driver.enable_dpi()
    if command == "info":
        return driver.bounds()
    if command == "record":
        recorded = []

        def append(item):
            recorded.append(step(item.pop("type"), **item))
            emit({"type": "status", "message": f"已录制 {len(recorded)} 步"})

        driver.record(stop, request["indicator"], append)
        if not recorded:
            return []
        return engine.validate({"version": 2, "name": "录制动作", "steps": recorded})["steps"]
    desktop = driver.Desktop(stop, FAILURES)
    if command == "capture":
        region = request.get("region")
        if (type(region) is not list or len(region) != 4 or any(type(i) is not int for i in region)
                or min(region[2:]) <= 0 or region[2] * region[3] > engine.MAX_PIXELS):
            raise ValueError("请框选不超过 1600 万像素的区域")
        image = desktop.capture(tuple(region))
        engine.validate({"version": 2, "name": "截图", "steps": [step("image", image=image)]})
        return image
    if command == "run" and request.get("preview") is False:
        return engine.run(request.get("flow"), desktop, emit, stop,
                          capture_failure=request.get("captureFailure", False))
    raise ValueError("无法识别的请求")


def serve(source, output):
    """Keep reading cancellations even while the worker is waiting on an OS operation."""
    lock = threading.Lock()
    active = None

    def send(**fields):
        with lock:
            output.write(json.dumps(fields, ensure_ascii=False, separators=(",", ":")) + "\n")
            output.flush()

    def execute(request, stop, done):
        ident = request["id"]
        try:
            result = dispatch(request, stop, lambda event: send(id=ident, event={"type": "log", **event}))
            response = {"result": result}
        except (ValueError, KeyError) as error:
            response = {"error": str(error) if isinstance(error, ValueError) else "请求缺少参数"}
        except Exception as error:
            response = {"error": str(error) if getattr(error, "safe_message", False)
                        else f"执行器异常（{type(error).__name__}）"}
        done.set()
        send(id=ident, **response)

    try:
        while line := source.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                break
            try:
                request = json.loads(line)
                if not isinstance(request, dict) or type(request.get("id")) is not int:
                    raise ValueError
            except (ValueError, RecursionError):
                send(id=None, error="请求格式无效")
                continue
            ident = request["id"]
            if request.get("command") == "stop":
                if active and ident == active[0]:
                    active[1].set()
                continue
            if active and not active[2].is_set():
                send(id=ident, error="请先结束当前操作")
                continue
            cancel, done = threading.Event(), threading.Event()
            worker = threading.Thread(target=execute, args=(request, cancel, done), daemon=True)
            active = ident, cancel, done, worker
            worker.start()
    finally:
        if active:
            active[1].set()
            active[3].join(timeout=3)


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        serve(sys.stdin, sys.stdout)
