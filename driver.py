"""Opt-in Windows desktop driver. Import is inert. All coordinates are physical pixels."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes as C
from ctypes import wintypes as W
from datetime import datetime
from io import BytesIO
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
import unicodedata

from PIL import Image, ImageGrab

from hotkeys import parse_hotkey

PNG_PREFIX = "data:image/png;base64,"
ULONG_PTR = C.c_size_t
_user32 = None


class DriverError(RuntimeError):
    """Display-safe fixed messages; never include recognized text or paths."""

    safe_message = True


class _Mouse(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("extra", ULONG_PTR)]


class _Key(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("extra", ULONG_PTR)]


class _Body(C.Union):
    _fields_ = [("mi", _Mouse), ("ki", _Key)]


class _Input(C.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", W.DWORD), ("data", _Body)]


class _RawDevice(C.Structure):
    _fields_ = [("page", W.USHORT), ("usage", W.USHORT), ("flags", W.DWORD), ("target", W.HWND)]


class _RawHeader(C.Structure):
    _fields_ = [("kind", W.DWORD), ("size", W.DWORD), ("device", W.HANDLE), ("param", W.WPARAM)]


class _RawMouse(C.Structure):
    _fields_ = [("header", _RawHeader), ("flags", W.USHORT), ("padding", W.USHORT),
                ("buttons", W.USHORT), ("delta", C.c_short), ("raw", W.DWORD),
                ("dx", W.LONG), ("dy", W.LONG), ("extra", W.DWORD)]


def _win():
    global _user32
    if _user32 is not None:
        return _user32
    if os.name != "nt":
        raise DriverError("桌面操作仅支持 Windows")
    api = C.WinDLL("user32", use_last_error=True)
    signatures = {
        "SetProcessDpiAwarenessContext": (W.BOOL, W.HANDLE),
        "SetThreadDpiAwarenessContext": (W.HANDLE, W.HANDLE),
        "GetSystemMetrics": (C.c_int, C.c_int),
        "GetPhysicalCursorPos": (W.BOOL, C.POINTER(W.POINT)),
        "MonitorFromPoint": (W.HANDLE, W.POINT, W.DWORD),
        "SendInput": (W.UINT, W.UINT, C.POINTER(_Input), C.c_int),
        "GetAsyncKeyState": (C.c_short, C.c_int),
        "IsWindow": (W.BOOL, W.HWND),
        "IsWindowVisible": (W.BOOL, W.HWND),
        "IsIconic": (W.BOOL, W.HWND),
        "MonitorFromRect": (W.HANDLE, C.POINTER(W.RECT), W.DWORD),
        "GetWindowRect": (W.BOOL, W.HWND, C.POINTER(W.RECT)),
        "CreateWindowExW": (W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                            C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID),
        "DestroyWindow": (W.BOOL, W.HWND),
        "RegisterRawInputDevices": (W.BOOL, C.POINTER(_RawDevice), W.UINT, W.UINT),
        "PeekMessageW": (W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT),
        "DefWindowProcW": (C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM),
        "GetRawInputData": (W.UINT, W.HANDLE, W.UINT, W.LPVOID, C.POINTER(W.UINT), W.UINT),
    }
    for name, (result, *params) in signatures.items():
        fn = getattr(api, name)
        fn.argtypes, fn.restype = params, result
    _user32 = api
    return api


def enable_dpi():
    """Call before constructing any native windows and from desktop workers."""
    win = _win()
    # Process awareness may already have been set by a manifest or GUI toolkit.
    win.SetProcessDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2
    if not win.SetThreadDpiAwarenessContext(-4):
        raise DriverError("无法启用物理像素坐标，请使用 Windows 10 1703 或更高版本")


def bounds():
    """(left, top, width, height) of the virtual desktop, including negative origins."""
    enable_dpi()
    rect = tuple(_win().GetSystemMetrics(index) for index in (76, 77, 78, 79))
    if min(rect[2:]) < 1:
        raise DriverError("无法获取显示器尺寸")
    return rect


def _check(stop):
    if stop.is_set():
        raise InterruptedError("操作已停止")


def _capture(region=None):
    left, top, width, height = bounds()
    box = None
    if region is not None:
        x, y, w, h = region
        if (not all(type(i) is int for i in region) or w <= 0 or h <= 0 or
                x < left or y < top or x + w > left + width or y + h > top + height):
            raise ValueError("选区必须在虚拟桌面内")
        box = (x, y, x + w, y + h)
    image = ImageGrab.grab(bbox=box, all_screens=True, include_layered_windows=True)
    if image.size != ((width, height) if box is None else (w, h)):
        raise DriverError("截图尺寸与桌面不一致，请确认显示器缩放后重试")
    return image, (left, top) if box is None else (x, y)


def _decode_template(url):
    if not isinstance(url, str) or not url.startswith(PNG_PREFIX):
        raise ValueError("模板必须是内嵌 PNG 图片")
    with BytesIO(base64.b64decode(url[len(PNG_PREFIX):], validate=True)) as data:
        with Image.open(data, formats=("PNG",)) as image:
            if image.width * image.height > 16_000_000:
                raise ValueError("模板像素过多，请重新框选目标区域")
            return image.convert("RGBA")


def match_image(screen, template, threshold):
    """1:1 RGB matching. Return coordinates relative to this screenshot, or None."""
    import cv2
    import numpy as np

    if not .5 <= threshold <= 1:
        raise ValueError("匹配阈值必须介于 0.5 与 1 之间")
    w, h = template.size
    if w > screen.width or h > screen.height or min(w, h) < 1:
        return None
    target = np.asarray(template.convert("RGBA"))
    alpha = target[:, :, 3]
    if not np.any(alpha):
        raise ValueError("模板完全透明，无法定位")
    pixels = np.ascontiguousarray(target[:, :, :3])
    frame = np.asarray(screen.convert("RGB"))
    # Squared RGB difference is defined even for a constant patch. OpenCV's
    # TM_CCOEFF_NORMED alone would report a perfect match everywhere for one.
    mask = None if alpha.min() == 255 else alpha.astype(np.float32) / 255.0
    scores = cv2.matchTemplate(frame, pixels, cv2.TM_SQDIFF, mask=mask)
    best, _, (x, y), _ = cv2.minMaxLoc(scores)
    if not math.isfinite(best):
        return None
    # Recalculate in the original patch to avoid float cancellation in the
    # integral-image path, especially when threshold is exactly one.
    patch = frame[y:y + h, x:x + w].astype(np.float32)
    difference = (patch - pixels) ** 2
    if mask is None:
        rms = math.sqrt(float(difference.mean()))
        spread = float(cv2.meanStdDev(pixels)[1].mean())
    else:
        weights = mask ** 2
        rms = math.sqrt(float((difference.mean(axis=2) * weights).sum() / weights.sum()))
        spread = float(cv2.meanStdDev(pixels, mask=alpha)[1].mean())
    if spread < .01 and np.count_nonzero(scores <= best + w * h) > 1:
        # Matching a flat swatch somewhere in a much larger flat area has no
        # defensible center. Do not dispatch a click to an arbitrary corner.
        return None
    # Tighten the tolerance of flat targets to avoid mistaking a blank wall
    # for a button. A uniform black/white mismatch can never pass.
    similarity = 1 - rms / min(255., max(36., spread * 4))
    return (x + w // 2, y + h // 2) if similarity >= threshold else None


# Fixed code only. The PNG goes through a binary pipe directly into WinRT.
# Neither the image nor the search string is part of a command or a file path.
_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$adapter = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
function Wait-WinRTResult($op, [Type]$type) {
    $task = $adapter.MakeGenericMethod($type).Invoke($null, @($op))
    $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Select-Object -First 1
    if ($null -eq $lang) { exit 4 }
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    if ($null -eq $engine) { exit 4 }
}
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($stream)
try {
    [Console]::OpenStandardInput().CopyTo($writer)
    $writer.Flush()
    $stream.Seek(0)
    $decoder = Wait-WinRTResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    if ([Math]::Max($decoder.PixelWidth, $decoder.PixelHeight) -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension) { exit 5 }
    $bitmap = Wait-WinRTResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    try {
        $result = Wait-WinRTResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @(foreach ($line in $result.Lines) {
            $words = @(foreach ($word in $line.Words) {
                $box = $word.BoundingRect
                [PSCustomObject]@{ t=$word.Text; x=$box.X; y=$box.Y; w=$box.Width; h=$box.Height }
            })
            [PSCustomObject]@{ words=$words }
        })
        ConvertTo-Json -InputObject $lines -Depth 5 -Compress
    } finally { $bitmap.Dispose() }
} finally {
    $writer.Dispose()
    $stream.Dispose()
}
"""


def _ocr_lines(screen, stop):
    _check(stop)
    if os.name != "nt":
        raise DriverError("系统文字识别仅支持 Windows")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with BytesIO() as data:
        screen.convert("RGB").save(data, format="PNG", compress_level=1)
        png = data.getvalue()
    _check(stop)
    with subprocess.Popen(
        [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _OCR],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        # Windows communicate() can block on a full stdin pipe before its
        # timeout takes effect. Keep cancellation on a separate calling thread.
        deadline = time.monotonic() + 20
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr-pipe") as pool:
            try:
                transfer = pool.submit(proc.communicate, input=png)
                while not transfer.done():
                    _check(stop)
                    if time.monotonic() >= deadline:
                        raise DriverError("系统文字识别超时，请缩小屏幕范围")
                    stop.wait(.05)
                output, _ = transfer.result()
            finally:
                # Kill before joining the worker so a blocked write is released.
                if proc.poll() is None:
                    proc.kill()
        _check(stop)
        if proc.returncode == 4:
            raise DriverError("未找到 Windows OCR 语言包，请先在系统语言设置中安装")
        if proc.returncode == 5:
            raise DriverError("截图尺寸超出 Windows OCR 上限")
        if proc.returncode:
            raise DriverError("Windows OCR 不可用，请检查语言包和 Windows PowerShell")
    return json.loads(output.decode("utf-8-sig"))


def _normalize(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def ocr_find(screen, text, stop):
    """Look for a case/space-insensitive phrase, union only the matched word boxes."""
    target = _normalize(text)
    if not target:
        raise ValueError("文字目标不能为空")
    for line in _ocr_lines(screen, stop):
        _check(stop)
        words = line["words"]
        pieces = [_normalize(word["t"]) for word in words]
        start = "".join(pieces).find(target)
        if start < 0:
            continue
        offset = 0
        matched = []
        for word, piece in zip(words, pieces):
            if offset < start + len(target) and offset + len(piece) > start:
                matched.append(word)
            offset += len(piece)
        left = min(m["x"] for m in matched)
        right = max(m["x"] + m["w"] for m in matched)
        top = min(m["y"] for m in matched)
        bottom = max(m["y"] + m["h"] for m in matched)
        return int((left + right) / 2), int((top + bottom) / 2)
    return None


_VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E,
    **{chr(k).lower(): k for k in (*range(0x41, 0x5B), *range(0x30, 0x3A))},
    **{f"f{n}": 0x6F + n for n in (1, 2, 3, 4, 5, 6, 7, 11)},
}
_EXTENDED = {"left", "up", "right", "down", "pageup", "pagedown", "home", "end", "insert", "delete"}


def _key(vk, flags=0, scan=0):
    return _Input(type=1, ki=_Key(vk, scan, flags, 0, 0))


def _mouse(flags, x=0, y=0, data=0):
    return _Input(type=0, mi=_Mouse(x, y, data, flags, 0, 0))


def _absolute(x, y, desktop):
    """Use each physical pixel's *center* in the 16-bit virtual-desktop range."""
    left, top, w, h = desktop
    if (type(x) is not int or type(y) is not int or not left <= x < left + w
            or not top <= y < top + h):
        raise DriverError("目标坐标不在虚拟桌面内")
    return (2 * (x - left) + 1) * 32768 // w, (2 * (y - top) + 1) * 32768 // h


def _move(x, y):
    dx, dy = _absolute(x, y, bounds())
    if not _win().MonitorFromPoint(W.POINT(x, y), 0):
        raise DriverError("目标坐标位于显示器之间的空白区域")
    return _mouse(0xC001, dx, dy)  # MOVE | ABSOLUTE | VIRTUALDESK


def _shortcut_events(keys):
    sequence = parse_hotkey(keys)
    return [_key(_VK[key], flags | (1 if key in _EXTENDED else 0))
            for order, flags in ((sequence, 0), (reversed(sequence), 2)) for key in order]


def _unicode_events(text):
    raw = text.encode("utf-16-le")
    result = []
    for i in range(0, len(raw), 2):
        unit = raw[i] | raw[i + 1] << 8
        result.extend((_key(0, 4, unit), _key(0, 6, unit)))
    return result


def _release(events):
    """Release only inputs whose down event Windows actually accepted."""
    held = {}
    for event in events:
        if event.type == 1:
            key = event.ki
            token = (key.wVk, key.wScan)
            if key.dwFlags & 2:
                held.pop(token, None)
            else:
                held[token] = _key(key.wVk, key.dwFlags | 2, key.wScan)
        elif event.mi.dwFlags in (2, 8):
            held[event.mi.dwFlags] = _mouse(event.mi.dwFlags * 2)
        elif event.mi.dwFlags in (4, 16):
            held.pop(event.mi.dwFlags // 2, None)
    return list(reversed(held.values()))


def _send(events, stop):
    _check(stop)
    if not events:
        return
    win = _win()
    count = len(events)
    batch = (_Input * count)(*events)
    _check(stop)
    written = win.SendInput(count, batch, C.sizeof(_Input))
    if written != count:
        releases = _release(events[:written])
        if releases:
            size = len(releases)
            win.SendInput(size, (_Input * size)(*releases), C.sizeof(_Input))
        raise DriverError("Windows 拒绝了输入，请确认目标窗口和当前程序权限一致")


class Desktop:
    def __init__(self, stop: threading.Event, failure_dir: str):
        self.stop = stop
        self.failure_dir = Path(failure_dir)

    def click(self, x, y, button="left"):
        _check(self.stop)
        if button not in ("left", "right", "double"):
            raise ValueError("未知鼠标按钮")
        down = 8 if button == "right" else 2
        pair = [_mouse(down), _mouse(2 * down)]
        _send([_move(x, y)] + pair * (2 if button == "double" else 1), self.stop)

    def scroll(self, amount, x=None, y=None):
        _check(self.stop)
        if type(amount) is not int or not 1 <= abs(amount) <= 20:
            raise ValueError("滚轮步数必须是 ±1 到 ±20 的整数")
        if (x is None) != (y is None):
            raise ValueError("滚动坐标不完整")
        events = [] if x is None else [_move(x, y)]
        events.append(_mouse(0x0800, data=amount * 120))
        _send(events, self.stop)

    def text(self, text):
        if not isinstance(text, str) or not 1 <= len(text) <= 2000 or "\0" in text:
            raise ValueError("输入文本长度或格式不正确")
        # Limit the work between stops. Never split a non-BMP codepoint.
        for i in range(0, len(text), 24):
            _send(_unicode_events(text[i:i + 24]), self.stop)

    def hotkey(self, keys):
        _send(_shortcut_events(keys), self.stop)

    def find_image(self, image, threshold=.85):
        _check(self.stop)
        template = _decode_template(image)
        screen, (left, top) = _capture()
        _check(self.stop)
        point = match_image(screen, template, threshold)
        _check(self.stop)
        return (left + point[0], top + point[1]) if point is not None else None

    def find_text(self, text):
        _check(self.stop)
        screen, (left, top) = _capture()
        point = ocr_find(screen, text, self.stop)
        _check(self.stop)
        return (left + point[0], top + point[1]) if point is not None else None

    def save_failure(self):
        _check(self.stop)
        image, _ = _capture()
        _check(self.stop)
        self.failure_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = self.failure_dir / f"failure-{stamp}-{secrets.token_hex(4)}.png"
        with path.open("xb") as output:
            image.save(output, format="PNG")
        return str(path)

    def capture(self, region=None):
        _check(self.stop)
        image, _ = _capture(region)
        with BytesIO() as data:
            image.save(data, format="PNG")
            _check(self.stop)
            return PNG_PREFIX + base64.b64encode(data.getvalue()).decode("ascii")

    def cursor(self):
        _check(self.stop)
        enable_dpi()
        point = W.POINT()
        if not _win().GetPhysicalCursorPos(C.byref(point)):
            raise DriverError("无法获取鼠标位置")
        return point.x, point.y


# Recording has a smaller, separate vocabulary from playback. No alphanumeric
# key codes, clipboard, text stream, keyboard hooks or raw keyboard registration.
_RECORDABLE = frozenset({
    "tab", "enter", "esc", "f5", "shift+tab", "ctrl+tab", "ctrl+shift+tab",
    "ctrl+home", "ctrl+end", "ctrl+pageup", "ctrl+pagedown", "alt+left", "alt+right",
})
_RECORD_BASES = tuple(sorted({item.split("+")[-1] for item in _RECORDABLE}))
_RECORD_LOCK = threading.Lock()
_RECORD_SECONDS = 120
_RECORD_STEPS = 300


def _indicator_rect(win, hwnd):
    if not hwnd or not win.IsWindow(hwnd) or not win.IsWindowVisible(hwnd) or win.IsIconic(hwnd):
        return None
    rect = W.RECT()
    if not win.GetWindowRect(hwnd, C.byref(rect)) or not win.MonitorFromRect(C.byref(rect), 0):
        return None
    if rect.left >= rect.right or rect.top >= rect.bottom:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def _keys_down(win):
    return {key for key in ("ctrl", "shift", "alt", *_RECORD_BASES)
            if win.GetAsyncKeyState(_VK[key]) & 0x8000}


def _shortcut_steps(pressed, previous):
    modifiers = [key for key in ("ctrl", "shift", "alt") if key in pressed]
    for key in _RECORD_BASES:
        if key in pressed and key not in previous:
            shortcut = "+".join([*modifiers, key])
            if shortcut in _RECORDABLE:
                yield {"type": "hotkey", "keys": shortcut}


def _mouse_packets(win, hwnd):
    # GetAsyncKeyState cannot detect the wheel. Read *only* mouse button/wheel
    # data addressed to our own temporary message-only window, in bounded batches.
    msg = W.MSG()
    for _ in range(128):
        if not win.PeekMessageW(C.byref(msg), hwnd, 0xFF, 0xFF, 1):  # WM_INPUT, PM_REMOVE
            break
        if msg.message != 0xFF:
            break
        raw = _RawMouse()
        size = W.UINT(C.sizeof(raw))
        try:
            received = win.GetRawInputData(msg.lParam, 0x10000003, C.byref(raw),
                                           C.byref(size), C.sizeof(_RawHeader))
        finally:
            win.DefWindowProcW(hwnd, msg.message, msg.wParam, msg.lParam)
        if received == C.sizeof(raw) and raw.header.kind == 0 and raw.buttons & 0x405:
            yield msg.pt.x, msg.pt.y, raw.buttons, raw.delta


def _mouse_steps(packets, rect, wheel):
    left, top, right, bottom = rect
    actions = []
    for x, y, buttons, delta in packets:
        if left <= x < right and top <= y < bottom:
            continue
        for flag, button in ((1, "left"), (4, "right")):
            if buttons & flag:
                actions.append(dict(type="click", x=x, y=y, button=button))
        if buttons & 0x400:
            wheel += delta
            ticks = math.trunc(wheel / 120)
            wheel -= ticks * 120
            if ticks:
                actions.append(dict(type="scroll", x=x, y=y, amount=max(-20, min(20, ticks))))
    return actions, wheel


def _record_loop(win, hwnd, indicator, stop, emit):
    deadline = time.monotonic() + _RECORD_SECONDS
    steps = []
    previous = None
    last = None
    wheel = 0
    while not stop.is_set() and time.monotonic() < deadline:
        rect = _indicator_rect(win, indicator)
        if not rect:
            break
        actions, wheel = _mouse_steps(_mouse_packets(win, hwnd), rect, wheel)
        pressed = _keys_down(win)
        if previous is not None:
            actions.extend(_shortcut_steps(pressed, previous))
        previous = pressed
        for action in actions:
            now = time.monotonic()
            if stop.is_set() or now >= deadline or not _indicator_rect(win, indicator):
                return steps
            gap = 0 if last is None else round((now - last) * 1000)
            pending = []
            while gap > 0:
                delay = min(gap, 60_000)
                pending.append(dict(type="wait", ms=delay))
                gap -= delay
            pending.append(action)
            if len(steps) + len(pending) > _RECORD_STEPS:
                return steps
            for step in pending:
                steps.append(step)
                emit(step.copy())
            if len(steps) >= _RECORD_STEPS:
                return steps
            last = now
        stop.wait(.012)
    return steps


def record(stop: threading.Event, indicator_hwnd: int, emit):
    """Record only during a user-started session with a visible status window.

    The caller owns the always-on-top indicator and stop hotkeys. The temporary
    raw mouse sink is removed on every exit, including errors and cancellation.
    """
    if stop.is_set():
        return []
    if type(indicator_hwnd) is not int or indicator_hwnd <= 0:
        raise DriverError("缺少录制指示窗口")
    enable_dpi()
    win = _win()
    if not _indicator_rect(win, indicator_hwnd):
        raise DriverError("录制指示窗口不可见，已取消录制")
    if not _RECORD_LOCK.acquire(blocking=False):
        raise DriverError("已有录制任务")
    try:
        # Built-in STATIC class, HWND_MESSAGE: this window is only a message queue.
        hwnd = win.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None)
        if not hwnd:
            raise DriverError("无法初始化本次录制")
        try:
            mouse = _RawDevice(1, 2, 0x100, hwnd)  # Generic Desktop / Mouse, INPUTSINK
            if not win.RegisterRawInputDevices(C.byref(mouse), 1, C.sizeof(mouse)):
                raise DriverError("无法启用鼠标录制")
            try:
                return _record_loop(win, hwnd, indicator_hwnd, stop, emit)
            finally:
                remove = _RawDevice(1, 2, 1, None)  # RIDEV_REMOVE
                win.RegisterRawInputDevices(C.byref(remove), 1, C.sizeof(remove))
        finally:
            win.DestroyWindow(hwnd)
    finally:
        _RECORD_LOCK.release()
