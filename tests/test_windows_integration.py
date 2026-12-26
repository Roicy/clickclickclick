"""Windows integration without real desktop input, hooks, screen content or focus.

A private HWND_MESSAGE receives only test-owned WM_APP packets. All desktop APIs
in the driver are replaced by the in-memory adapter below before any workflow runs.
"""

from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
from threading import Event

from PIL import Image, ImageDraw, ImageFont
import pytest

import driver
import engine

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Requires Win32 and Windows OCR")
SOURCE, REPLAY = 0x8001, 0x8002
DESKTOP = (-420, -120, 800, 240)


@contextmanager
def _private_queue():
    # Only these four Win32 calls are used. In particular, the test never
    # registers an input device, polls key state or calls the OS SendInput.
    win = C.WinDLL("user32", use_last_error=True)
    win.CreateWindowExW.argtypes = (W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                                   C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
    win.CreateWindowExW.restype = W.HWND
    win.DestroyWindow.argtypes = (W.HWND,)
    win.PostMessageW.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    win.PeekMessageW.argtypes = (C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
    hwnd = win.CreateWindowExW(0, "STATIC", "Synthetic test", 0, 0, 0, 0, 0, -3, None, None, None)
    if not hwnd:
        raise C.WinError(C.get_last_error())

    def post(channel, x, y, flags, delta=0):
        assert channel in (SOURCE, REPLAY)
        coords = (x & 0xffff) | ((y & 0xffff) << 16)
        if not win.PostMessageW(hwnd, channel, flags | ((delta & 0xffff) << 16), coords):
            raise C.WinError(C.get_last_error())

    def drain(channel):
        msg = W.MSG()
        while win.PeekMessageW(C.byref(msg), hwnd, channel, channel, 1):
            assert msg.hWnd == hwnd and msg.message == channel
            yield (C.c_short(msg.lParam).value, C.c_short(msg.lParam >> 16).value,
                   msg.wParam & 0xffff, C.c_short(msg.wParam >> 16).value)

    try:
        yield hwnd, post, drain
    finally:
        win.DestroyWindow(hwnd)


class _Canvas:
    def __init__(self, post, drain):
        self.post = post
        self.drain = drain
        self.cursor = None
        self.image = Image.new("RGB", DESKTOP[2:], "white")
        self.target = Image.new("RGB", (48, 36), "navy")
        ImageDraw.Draw(self.target).rectangle((10, 8, 20, 21), fill="yellow")
        self.image.paste(self.target, (40, 35))

    def grab(self, *, bbox, all_screens, include_layered_windows):
        assert all_screens and include_layered_windows
        if bbox is None:
            return self.image.copy()
        left, top, right, bottom = bbox
        return self.image.crop((left + 420, top + 120, right + 420, bottom + 120))

    @staticmethod
    def MonitorFromPoint(point, flags):
        return int(-420 <= point.x < 380 and -120 <= point.y < 120)

    def PeekMessageW(self, message, hwnd, first, last, remove):
        # Translate the private test packet to the ctypes structure expected by
        # the recorder. This never asks the OS for an actual WM_INPUT event.
        assert first == last == 0xff and remove == 1
        item = next(self.drain(SOURCE), None)
        if item is None:
            return False
        msg = message._obj
        msg.message, msg.lParam = 0xff, 42
        msg.pt.x, msg.pt.y, self.flags, self.delta = item
        return True

    def GetRawInputData(self, token, command, buffer, length, header_size):
        assert token == 42 and command == 0x10000003
        assert length._obj.value == C.sizeof(driver._RawMouse)
        assert header_size == C.sizeof(driver._RawHeader)
        buffer._obj.buttons, buffer._obj.delta = self.flags, self.delta
        return length._obj.value

    @staticmethod
    def DefWindowProcW(hwnd, message, wparam, lparam):
        assert message == 0xff and lparam == 42

    def SendInput(self, count, events, size):
        # Decode the driver's real ctypes event array, but deliver to our queue only.
        left, top, width, height = DESKTOP
        assert size == C.sizeof(driver._Input)
        for event in events:
            assert event.type == 0
            item = event.mi
            if item.dwFlags == 0xC001:
                self.cursor = (left + item.dx * width // 65536, top + item.dy * height // 65536)
            elif item.dwFlags in (2, 8, 0x800):
                flag = {2: 1, 8: 4, 0x800: 0x400}[item.dwFlags]
                self.post(REPLAY, *self.cursor, flag, C.c_int32(item.mouseData).value)
            else:
                assert item.dwFlags in (4, 16)
        return count


@pytest.fixture
def isolated(monkeypatch):
    with _private_queue() as (hwnd, post, drain):
        canvas = _Canvas(post, drain)
        monkeypatch.setattr(driver, "_win", lambda: canvas)
        monkeypatch.setattr(driver, "bounds", lambda: DESKTOP)
        monkeypatch.setattr(driver.ImageGrab, "grab", canvas.grab)
        monkeypatch.setattr(driver, "_indicator_rect", lambda *_: (-15, -10, 15, 10))
        monkeypatch.setattr(driver, "_keys_down", lambda *_: set())
        yield hwnd, post, drain, canvas


def _play(steps, tmp_path):
    stop = Event()
    flow = {"version": 2, "name": "内存画布", "steps": [
        dict(item, id=f"test_{i}") for i, item in enumerate(steps)
    ]}
    result = engine.run(flow, driver.Desktop(stop, tmp_path), lambda _: None, stop)
    assert result["status"] == "completed", result


def test_private_record_to_playback(isolated, tmp_path):
    hwnd, post, drain, canvas = isolated
    events = [(-356, -67, 1, 0), (200, 47, 4, 0), (-5, 45, 0x400, -240)]
    post(SOURCE, 0, 0, 1)  # Synthetic stop indicator. Its click must be filtered out.
    for item in events:
        post(SOURCE, *item)
    stop = Event()
    stop.wait = lambda _: stop.set()  # One fixed synthetic input frame.
    emitted = []
    recorded = driver._record_loop(canvas, hwnd, hwnd, stop, emitted.append)
    assert recorded == emitted
    assert [s["type"] for s in emitted if s["type"] != "wait"] == ["click", "click", "scroll"]
    _play(recorded, tmp_path)
    assert list(drain(REPLAY)) == events


def test_private_image_and_windows_ocr_clicks(isolated, tmp_path):
    _, _, drain, canvas = isolated
    font = ImageFont.truetype(str(Path(os.environ["SystemRoot"]) / "Fonts" / "arial.ttf"), 60)
    ImageDraw.Draw(canvas.image).text((500, 120), "ABC", font=font, fill="black")
    template = driver.Desktop(Event(), tmp_path).capture((-380, -85, 48, 36))
    _play([{"type": "image", "image": template, "threshold": 1, "timeout": 0},
           {"type": "ocr", "text": "abc", "timeout": 0}], tmp_path)
    icon, text = list(drain(REPLAY))
    assert icon == (-356, -67, 1, 0)
    assert 110 <= text[0] <= 180 and 10 <= text[1] <= 65 and text[2:] == (1, 0)
    assert not list(tmp_path.iterdir())
