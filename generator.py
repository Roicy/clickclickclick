"""A small, offline grammar. Parsing either consumes the whole prompt or fails."""

import re
import uuid
from decimal import Decimal

from engine import validate


def step(kind, **fields):
    return {"id": uuid.uuid4().hex[:16], "type": kind, **fields}


_ALIASES = {"回车": "enter", "回车键": "enter", "空格": "space", "空格键": "space",
            "退格": "backspace", "删除": "delete", "制表键": "tab", "退出": "esc",
            "上": "up", "下": "down", "左": "left", "右": "right"}


def _atom(clause, strings):
    if m := re.fullmatch(r"(?:等待|延时|暂停)\s*(\d{1,6}(?:\.\d{1,3})?)\s*(毫秒|秒|ms|s)", clause, re.I):
        ms = Decimal(m[1]) * (1 if m[2].lower() in ("ms", "毫秒") else 1000)
        if ms != int(ms):
            raise ValueError("等待时间最小单位为毫秒")
        return step("wait", ms=int(ms))
    if m := re.fullmatch(r"(点击|单击|双击|右键点击|右击|右键|左键)\s*(?:坐标)?\s*"
                         r"([(（]?)\s*(-?\d{1,6})\s*[,，]\s*(-?\d{1,6})\s*([)）]?)", clause):
        if bool(m[2]) != bool(m[5]):
            raise ValueError("坐标括号不完整")
        button = "double" if m[1] == "双击" else "right" if m[1].startswith("右") else "left"
        return step("click", x=int(m[3]), y=int(m[4]), button=button)
    if m := re.fullmatch(r"向?([上下])滚动\s*(\d{1,3})\s*格", clause):
        return step("scroll", amount=int(m[2]) * (1 if m[1] == "上" else -1))
    if m := re.fullmatch(r"(?:按下|按|快捷键)\s*(.+)", clause):
        keys = [_ALIASES.get(k.strip(), k.strip().lower()) for k in re.split("[+＋]", m[1])]
        return step("hotkey", keys="+".join(keys))
    if m := re.fullmatch(r"(输入|输入文本|键入|点击文字|等待文字|等待出现文字)\s*\x01(\d+)\x02", clause):
        value = strings[int(m[2])]
        if m[1] in ("输入", "输入文本", "键入"):
            return step("text", text=value)
        return step("ocr", text=value, action="click" if m[1] == "点击文字" else "wait")
    raise ValueError("无法识别完整指令。请用逗号或换行分隔动作，输入内容加双引号")


def generate(prompt):
    """A leading repeat or if scopes over the remaining actions. No evaluation or I/O."""
    if not isinstance(prompt, str) or not 1 <= len(prompt) <= 4000 or re.search(r"[\x00-\x08]", prompt):
        raise ValueError("请填写 1 至 4000 字的中文指令")
    strings = []

    def protect(match):
        strings.append(match[0][1:-1])
        return f"\x01{len(strings)-1}\x02"

    source = re.sub(r'“[^”]*”|"[^"]*"|「[^」]*」', protect, prompt).strip().rstrip("。")

    def sequence(value):
        clauses = [s.strip() for s in re.split(r"(?:[;；。\n]|(?<!\d)[,，]|然后|接着)", value) if s.strip()]
        if not clauses:
            raise ValueError("请补充要执行的动作")
        return [_atom(s, strings) for s in clauses]

    # A comma after a number separates actions only when it isn't part of a coordinate.
    source = re.sub(r"(?<=\d)[ \t]+(?=[,，])", "", source)
    source = re.sub(r"(?<=\d)[,，](?!\s*-?\d)", "；", source)
    if m := re.fullmatch(r"(?:重复|循环)\s*(\d{1,4})\s*次\s*[:：](.*)", source, re.S):
        steps = [step("repeat", count=int(m[1]), steps=sequence(m[2]))]
    elif m := re.fullmatch(r"如果(?:出现|找到|存在)(?:文字)?\s*\x01(\d+)\x02\s*[:：](.*)", source, re.S):
        yes, sep, no = m[2].partition("否则")
        steps = [step("if", condition="ocr", text=strings[int(m[1])],
                      **{"then": sequence(yes), "else": sequence(no.strip().lstrip(":：")) if sep else []})]
    else:
        steps = sequence(source)
    return validate({"version": 2, "name": "指令生成的流程", "steps": steps})
