"""Shortcut grammar shared by the workflow interpreter and the Windows driver."""

import string

MODIFIERS = ("ctrl", "shift", "alt")
BASE_KEYS = frozenset(
    [*string.ascii_lowercase, *string.digits]
    + "f1 f2 f3 f4 f5 f6 f7 f11 enter tab esc space backspace delete".split()
    + "up down left right home end pageup pagedown insert".split()
)


def parse_hotkey(keys: str) -> tuple[str, ...]:
    """Return canonical modifier order and a single base key, without aliases."""
    if type(keys) is not str or not 1 <= len(keys) <= 32:
        raise ValueError("快捷键格式不正确")
    *prefix, key = keys.split("+")
    modifiers = set(prefix)
    if key not in BASE_KEYS or len(prefix) != len(modifiers) or not modifiers.issubset(MODIFIERS):
        raise ValueError("请使用小写键名和加号，F8、F9、F10、F12 为保留键")
    if (("alt" in modifiers and key in ("f4", "tab"))
            or ("ctrl" in modifiers and key == "esc")
            or ({"ctrl", "alt"} <= modifiers and key == "delete")):
        raise ValueError("不支持此系统快捷键")
    return (*(mod for mod in MODIFIERS if mod in modifiers), key)
