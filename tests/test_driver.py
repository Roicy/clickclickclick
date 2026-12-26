"""All desktop APIs are mocked. The optional WinRT check sees only generated text."""

from io import BytesIO
import base64
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

import driver as d
from hotkeys import BASE_KEYS, MODIFIERS


@pytest.fixture(autouse=True)
def no_desktop(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("No real system input or desktop capture in these tests")

    monkeypatch.setattr(d, "_win", blocked)
    monkeypatch.setattr(d.ImageGrab, "grab", blocked)


def _png(image):
    buf = BytesIO()
    image.save(buf, "PNG")
    return d.PNG_PREFIX + base64.b64encode(buf.getvalue()).decode("ascii")


def test_image_exact_mask_and_flat_color():
    drawn = Image.new("RGB", (90, 60), "white")
    target = Image.new("RGB", (8, 10), "orange")
    ImageDraw.Draw(target).rectangle((2, 1, 5, 8), fill="navy")
    drawn.paste(target, (32, 13))
    assert d.match_image(drawn, target, 1) == (36, 18)
    assert d.match_image(target, drawn, .85) is None
    assert d.match_image(drawn, Image.new("RGB", (8, 10), "gray"), .85) is None
    assert d.match_image(drawn, Image.new("RGB", (8, 10), "black"), .5) is None
    flat = Image.new("RGB", (8, 10), "gray")
    assert d.match_image(Image.new("RGB", (90, 60), "gray"), flat, .85) is None
    drawn.paste(flat, (1, 2))
    assert d.match_image(drawn, flat, 1) == (5, 7)
    transparent = Image.new("RGBA", (12, 14))
    with pytest.raises(ValueError, match="透明"):
        d.match_image(drawn, transparent, .8)
    transparent.paste(target, (2, 2))
    assert d.match_image(drawn, transparent, 1) == (36, 18)


def test_virtual_capture_and_origin(monkeypatch, tmp_path):
    image = Image.new("RGB", (150, 60), "white")
    target = Image.new("RGB", (10, 10), "black")
    image.paste(target, (15, 5))
    monkeypatch.setattr(d, "bounds", lambda: (-100, -30, 150, 60))

    def grab(*, bbox, all_screens, include_layered_windows):
        assert all_screens and include_layered_windows
        if not bbox:
            return image
        assert bbox == (-85, -25, -75, -15)
        return target

    monkeypatch.setattr(d.ImageGrab, "grab", grab)
    api = d.Desktop(threading.Event(), str(tmp_path))
    assert d._decode_template(api.capture()).size == image.size
    assert d._decode_template(api.capture((-85, -25, 10, 10))).size == target.size
    with pytest.raises(ValueError):
        api.capture((-101, 0, 10, 10))
    assert api.find_image(_png(target), 1) == (-80, -20)
    monkeypatch.setattr(d, "ocr_find", lambda *a: (20, 10))
    assert api.find_text("test") == (-80, -20)
    assert not list(tmp_path.iterdir())
    path = Path(api.save_failure())
    assert path.parent == tmp_path and path.suffix == ".png"
    with Image.open(path) as saved:
        assert saved.size == image.size


def test_pixel_center_across_monitors():
    rect = (-1920, -1050, 4480, 2490)
    for x, y in [(-1920, -1050), (0, 0), (-1, 8), (2559, 1439)]:
        nx, ny = d._absolute(x, y, rect)
        assert 0 <= nx <= 65535 and 0 <= ny <= 65535
        assert (nx * rect[2] // 65536 + rect[0], ny * rect[3] // 65536 + rect[1]) == (x, y)
    with pytest.raises(d.DriverError):
        d._absolute(-1921, 0, rect)


def test_mouse_and_shortcuts_use_bounded_batches(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(d, "_move", lambda x, y: d._mouse(0xC001, x, y))
    monkeypatch.setattr(d, "_send", lambda batch, stop: sent.append(batch))
    api = d.Desktop(threading.Event(), str(tmp_path))
    api.click(1, 2, "left")
    api.click(1, 2, "right")
    api.click(1, 2, "double")
    api.scroll(-2)
    api.scroll(3, -22, 13)
    assert [[e.mi.dwFlags for e in batch] for batch in sent] == [
        [0xC001, 2, 4], [0xC001, 8, 16], [0xC001, 2, 4, 2, 4], [0x800], [0xC001, 0x800],
    ]
    assert sent[3][-1].mi.mouseData == 2**32 - 240
    assert sent[4][-1].mi.mouseData == 360
    with pytest.raises(ValueError):
        api.scroll(1, x=10)
    api.hotkey("shift+ctrl+s")
    assert [e.ki.wVk for e in sent[-1]] == [17, 16, 83, 83, 16, 17]
    assert [e.ki.dwFlags for e in sent[-1]] == [0, 0, 0, 2, 2, 2]
    assert [e.ki.dwFlags for e in d._shortcut_events("home")] == [1, 3]
    assert set(d._VK) == set(BASE_KEYS).union(MODIFIERS)
    with pytest.raises(ValueError):
        api.hotkey("alt+f4")


def test_unicode_stop_and_partial_release(monkeypatch, tmp_path):
    batches = []
    stop = threading.Event()
    api = d.Desktop(stop, str(tmp_path))

    def send(count, events, size):
        batches.append(list(events))
        stop.set()
        return count

    monkeypatch.setattr(d, "_win", lambda: SimpleNamespace(SendInput=send))
    with pytest.raises(InterruptedError):
        api.text("汉" * 23 + "😀abc")
    assert len(batches) == 1
    assert [e.ki.wScan for e in batches[0][-4:]] == [0xD83D, 0xD83D, 0xDE00, 0xDE00]
    assert [e.ki.dwFlags for e in batches[0][-4:]] == [4, 6, 4, 6]
    stop.clear()
    batches.clear()

    def partial(count, events, size):
        batches.append(list(events))
        return 2

    monkeypatch.setattr(d, "_win", lambda: SimpleNamespace(SendInput=partial))
    with pytest.raises(d.DriverError):
        api.hotkey("ctrl+shift+s")
    assert [e.ki.wVk for e in batches[1]] == [16, 17]
    assert [e.ki.dwFlags for e in batches[1]] == [2, 2]


def test_ocr_matched_boxes_not_whole_line(monkeypatch):
    def lines(image, stop):
        return [{"words": [dict(t=t, x=10 * i, y=3, w=10, h=12)
                           for i, t in enumerate(["前", "确", "认", "ＡBC", "后"])]}]

    monkeypatch.setattr(d, "_ocr_lines", lines)
    stop = threading.Event()
    assert d.ocr_find(None, "确认 abc", stop) == (25, 9)
    assert d.ocr_find(None, "提交", stop) is None


@pytest.mark.parametrize("abort", ["stop", "timeout"])
def test_ocr_cleans_up_interrupted_worker(monkeypatch, abort):
    stop = threading.Event()
    killed = threading.Event()
    writing = threading.Event()
    closed = threading.Event()

    class Process:
        def __init__(self, args, **kwargs):
            assert "env" not in kwargs and kwargs["stdin"] == subprocess.PIPE
            assert args[-2:] == ["-Command", d._OCR]
            assert "InMemoryRandomAccessStream" in args[-1]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def poll(self):
            return 1 if killed.is_set() else None

        def kill(self):
            killed.set()

        def communicate(self, *, input):
            assert input.startswith(b"\x89PNG\r\n\x1a\n")
            writing.set()
            if abort == "stop":
                stop.set()
            if killed.wait(timeout=2):
                closed.set()
            return b"", None

    if os.name != "nt":
        pytest.skip("Windows PowerShell launcher")
    def clock():
        return 21 if abort == "timeout" and writing.is_set() else 0

    monkeypatch.setattr(d, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(d.subprocess, "Popen", Process)
    with pytest.raises(InterruptedError if abort == "stop" else d.DriverError):
        d._ocr_lines(Image.new("RGB", (10, 10)), stop)
    assert writing.is_set() and killed.is_set() and closed.is_set()


@pytest.mark.skipif(os.name != "nt", reason="Windows binary stdin pipe")
def test_cancel_real_blocked_pipe(monkeypatch):
    # A test-only child never reads stdin. The 1.4 MB synthetic PNG exceeds
    # the anonymous pipe buffer and keeps the writer blocked until cancellation.
    real_popen = subprocess.Popen
    stop = threading.Event()
    children = []

    def nonreader(args, **kwargs):
        assert args[-1] == d._OCR
        child = real_popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(5)"], **kwargs)
        children.append(child)
        threading.Timer(.08, stop.set).start()
        return child

    monkeypatch.setattr(d.subprocess, "Popen", nonreader)
    image = Image.frombytes("RGB", (800, 600), os.urandom(800 * 600 * 3))
    with pytest.raises(InterruptedError):
        d._ocr_lines(image, stop)
    assert len(children) == 1 and children[0].returncode not in (None, 0)
    assert children[0].stdin.closed and children[0].stdout.closed


@pytest.mark.skipif(os.name != "nt", reason="Windows OCR")
def test_local_windows_ocr_synthetic_text():
    fonts = Path(os.environ["SystemRoot"]) / "Fonts"
    if not (fonts / "msyh.ttc").is_file():
        pytest.skip("Chinese font not installed")
    image = Image.new("RGB", (640, 160), "white")
    font = ImageFont.truetype(str(fonts / "msyh.ttc"), 60)
    ImageDraw.Draw(image).text((30, 20), "测试文字 ABC", font=font, fill="black")
    x, y = d.ocr_find(image, "abc", threading.Event())
    assert 250 < x < 450 and 25 < y < 120


def test_record_filters_clicks_wheel_and_keys():
    packets = [(2, 2, 1, 0), (-24, 4, 4, 0), (30, 50, 0x400, -70), (30, 50, 0x400, -50)]
    actions, wheel = d._mouse_steps(packets, (0, 0, 10, 10), 0)
    assert actions == [
        dict(type="click", x=-24, y=4, button="right"),
        dict(type="scroll", x=30, y=50, amount=-1),
    ]
    assert wheel == 0
    read = []
    d._keys_down(SimpleNamespace(GetAsyncKeyState=lambda code: read.append(code) or 0))
    assert not set(read).intersection(range(0x30, 0x5B))
    assert not list(d._shortcut_steps({"ctrl", "c"}, set()))
    assert not list(d._shortcut_steps({"ctrl", "tab"}, {"tab"}))
    assert list(d._shortcut_steps({"ctrl", "tab"}, set())) == [{"type": "hotkey", "keys": "ctrl+tab"}]


def test_record_limit_and_visibility(monkeypatch):
    steps = []
    timer = iter((0., 0., .1, .2, .9, 121.))
    monkeypatch.setattr(d, "time", SimpleNamespace(monotonic=lambda: next(timer)))
    monkeypatch.setattr(d, "_indicator_rect", lambda *_: (0, 0, 5, 5))
    monkeypatch.setattr(d, "_keys_down", lambda *_: set())
    monkeypatch.setattr(d, "_mouse_packets", lambda *_: [(20, 10, 1, 0)])
    assert d._record_loop(None, 1, 2, threading.Event(), steps.append) == steps
    assert [i["type"] for i in steps] == ["click", "wait", "click"]
    assert steps[1]["ms"] == 800
    monkeypatch.setattr(d, "_indicator_rect", lambda *_: None)
    monkeypatch.setattr(d, "enable_dpi", lambda: None)
    monkeypatch.setattr(d, "_win", lambda: None)
    with pytest.raises(d.DriverError):
        d.record(threading.Event(), 1, steps.append)


def test_remove_raw_mouse_even_on_exception(monkeypatch):
    calls = []
    def register(ptr, count, size):
        item = ptr._obj
        calls.append((item.page, item.usage, item.flags, item.target))
        return 1

    def fail(*args):
        raise RuntimeError("test failure")

    win = SimpleNamespace(CreateWindowExW=lambda *_: 5, RegisterRawInputDevices=register,
                          DestroyWindow=lambda wnd: calls.append(wnd))
    monkeypatch.setattr(d, "_win", lambda: win)
    monkeypatch.setattr(d, "_indicator_rect", lambda *_: (0, 0, 50, 50))
    monkeypatch.setattr(d, "enable_dpi", lambda: None)
    monkeypatch.setattr(d, "_record_loop", fail)
    with pytest.raises(RuntimeError, match="test failure"):
        d.record(threading.Event(), 12, calls.append)
    assert calls == [(1, 2, 0x100, 5), (1, 2, 1, None), 5]
    assert not d._RECORD_LOCK.locked()
