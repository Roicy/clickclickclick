"""Offline tests. No driver, GUI, screen, keyboard, network or real delays are needed."""

import base64
import binascii
import struct
import threading
import unittest
import zlib
from unittest.mock import Mock, call, patch

import engine
from hotkeys import parse_hotkey


def png(width=1, height=1):
    def chunk(tag, body):
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", binascii.crc32(tag + body)))

    raw = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def step(identifier, kind, **options):
    return {"id": identifier, "type": kind, **options}


def flow(*steps):
    return {"version": 2, "name": "测试", "steps": list(steps)}


def condition(identifier, yes, no, **target):
    return step(identifier, "if", **{"then": yes, "else": no}, **target)


class ValidationTests(unittest.TestCase):
    def test_defaults_are_applied_without_mutating_input(self):
        source = flow(step("a", "image", image=png()), step("b", "click", x=-1, y=0))
        result = engine.validate(source)
        self.assertEqual(engine.validate(result), result)
        self.assertNotIn("timeout", source["steps"][0])
        self.assertEqual(result["steps"][0]["action"], "click")
        self.assertEqual(result["steps"][0]["timeout"], 5000)
        self.assertEqual(result["steps"][0]["threshold"], 0.85)
        self.assertEqual(result["steps"][1]["button"], "left")

    def test_bad_types_and_unknown_fields(self):
        valid = step("x", "wait", ms=0)
        values = [
            None, [], {}, flow(), {**flow(valid), "version": 2.0},
            {**flow(valid), "path": "/tmp/file"}, flow(valid, valid), flow({**valid, "id": ""}),
            flow({**valid, "enabled": 1}), flow({**valid, "label": 0}), flow({"type": []}),
            flow({**valid, "extra": "unknown"}), flow(step("a", "script", code="pass")),
            flow(step("a", "text", text="\x00")), flow(step("a", "text", text="x" * 2001)),
            flow(step("a", "image", image=png(), threshold=float("nan"))),
            flow(step("a", "image", image=png(), threshold=float("inf"))),
            flow(step("a", "image", image=png(), threshold=True)),
            flow(step("a", "ocr", text=" ", timeout=0)),
            flow(step("a", "scroll", amount=2, x=-1)), flow(step("a", "scroll", amount=0)),
            flow(step("a", "wait", ms=-1)), flow(step("a", "wait", ms=60001)),
            flow(step("a", "click", x=True, y=1)), flow(step("a", "click", x=1.0, y=0)),
            flow(step("a", "repeat", count=101, steps=[])),
            flow(condition("a", [], [], condition="ocr", text="a", image=png())),
        ]
        for index, value in enumerate(values):
            with self.subTest(case=index):
                with self.assertRaises(engine.ValidationError):
                    engine.validate(value)

    def test_limits_include_nested_disabled_and_unselected_branches(self):
        items = [step(str(i), "wait", ms=0) for i in range(300)]
        self.assertEqual(len(engine.validate(flow(*items))["steps"]), 300)
        with self.assertRaises(engine.ValidationError):
            engine.validate(flow(step("loop", "repeat", count=1, enabled=False, steps=items)))
        current = step("a", "wait", ms=1)
        for i in range(5):
            current = step(str(i), "repeat", steps=[current], count=1)
        engine.validate(flow(current))
        with self.assertRaises(engine.ValidationError):
            engine.validate(flow(condition("six", [], [current], condition="ocr", text="yes")))
        with self.assertRaises(engine.ValidationError):
            engine.validate(flow(condition("a", [items[0]], [items[0]], condition="image", image=png())))

    def test_image_rejects_external_inputs_corruption_and_size_limits(self):
        for value in ("file:///tmp/x.png", "https://example.invalid/x", "data:image/png;base64,?!!",
                      "data:image/png;base64,MTIzNA==", png()[:-6] + "aaaaaa", png(4001, 4000)):
            with self.subTest(prefix=value[:24]):
                with self.assertRaises(engine.ValidationError):
                    engine.validate(flow(step("a", "image", image=value)))
        with patch.object(engine, "MAX_IMAGES_TOTAL", 100):
            with self.assertRaises(engine.ValidationError):
                engine.validate(flow(step("a", "image", image=png()), step("b", "image", image=png())))

    def test_shortcut_parser_and_workflow_use_identical_grammar(self):
        self.assertEqual(parse_hotkey("shift+ctrl+s"), ("ctrl", "shift", "s"))
        normalized = engine.validate(flow(step("h", "hotkey", keys="alt+ctrl+pageup")))
        self.assertEqual(normalized["steps"][0]["keys"], "ctrl+alt+pageup")
        for key in ["f8", "f9", "f10", "f12", "win+r", "ctrl+esc", "alt+f4", "alt+tab",
                    "ctrl+alt+delete", "ctrl+ctrl+a", "shift", "Ctrl+s", "a+b", "ctrl++s"]:
            with self.subTest(keys=key):
                with self.assertRaises(engine.ValidationError):
                    engine.validate(flow(step("a", "hotkey", keys=key)))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.driver = Mock(spec=["click", "text", "scroll", "hotkey", "find_image", "find_text", "save_failure"])
        self.events = []
        self.stop = threading.Event()
        self.now = 0.0
        self.clock = patch.object(engine, "_now", lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def execute(self, *steps, **kwargs):
        return engine.run(flow(*steps), self.driver, self.events.append, self.stop, **kwargs)

    def advance(self, seconds):
        self.now += seconds
        return False

    def test_preview_visits_both_branches_once_without_driver_or_delays(self):
        repeated = step("loop", "repeat", count=100, steps=[
            step("typed", "text", text="private text"), step("delay", "wait", ms=60000)])
        branch = condition("conditional", [repeated], [step("other", "image", image=png())],
                           condition="ocr", text="private target")
        with patch.object(self.stop, "wait", side_effect=AssertionError):
            result = self.execute(branch, preview=True, capture_failure=True)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(self.driver.mock_calls)
        self.assertEqual(sum(e["id"] == "typed" for e in self.events), 1)
        self.assertTrue(any(e["id"] == "other" for e in self.events))
        self.assertTrue(all("模拟" in e["message"] for e in self.events))
        self.assertNotIn("private", str(self.events))
        self.assertNotIn("base64", str(self.events))

    def test_invalid_late_step_prevents_any_desktop_interaction(self):
        result = self.execute(step("early", "click", x=2, y=3),
                              step("late", "wait", enabled=False, ms=60001), capture_failure=True)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.events[0]["level"], "error")
        self.assertFalse(self.driver.mock_calls)

    def test_nested_execution_uses_only_selected_branch_without_condition_clicks(self):
        self.driver.find_text.side_effect = [(0, 0), None]
        branch = condition("choose",
                           [step("yes", "hotkey", keys="shift+ctrl+s")],
                           [step("no", "scroll", amount=-1, x=-120, y=50)],
                           condition="ocr", text="search term")
        result = self.execute(step("loop", "repeat", count=2, steps=[branch]),
                              step("off", "click", x=5, y=3, enabled=False),
                              step("text", "text", text="line 1\nline 2"),
                              step("click", "click", x=-5, y=10, button="double"))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.driver.mock_calls, [
            call.find_text("search term"), call.hotkey("ctrl+shift+s"),
            call.find_text("search term"), call.scroll(-1, -120, 50),
            call.text("line 1\nline 2"), call.click(-5, 10, "double")])
        self.assertNotIn("line 1", str(self.events))
        self.assertNotIn("search term", str(self.events))

    def test_retry_then_single_click_and_wait_only(self):
        self.driver.find_image.side_effect = [None, (0, -5)]
        self.driver.find_text.return_value = (4, 11)
        with patch.object(self.stop, "wait", side_effect=self.advance):
            result = self.execute(step("img", "image", image=png(), timeout=1000),
                                  step("wait", "ocr", text="ready", action="wait", timeout=0))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.now, engine.POLL_SECONDS)
        self.driver.click.assert_called_once_with(0, -5, "left")
        self.driver.find_text.assert_called_once_with("ready")

    def test_late_match_never_clicks(self):
        def slowly_find(_):
            self.advance(2)
            return 1, 2

        self.driver.find_text.side_effect = slowly_find
        self.assertEqual(self.execute(step("a", "ocr", text="ok", timeout=20))["status"], "failed")
        self.driver.click.assert_not_called()
        self.driver.save_failure.assert_not_called()

    def test_find_timeout_and_failed_capture_preserve_the_original_failure(self):
        self.driver.find_text.return_value = None
        self.driver.save_failure.side_effect = OSError("private path")
        with patch.object(self.stop, "wait", side_effect=self.advance):
            result = self.execute(step("target", "ocr", text="text", timeout=400), capture_failure=True)
        self.assertEqual(self.now, 0.4)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.events[-1]["id"], "target")
        self.assertIn("400", result["message"])
        self.assertNotIn("private", str(self.events))
        self.driver.save_failure.assert_called_once_with()

    def test_stop_after_recognition_prevents_click_or_failure_capture(self):
        def interrupted(*args):
            self.stop.set()
            return 2, 1

        self.driver.find_image.side_effect = interrupted
        result = self.execute(step("img", "image", image=png()), capture_failure=True)
        self.assertEqual(result["status"], "stopped")
        self.driver.click.assert_not_called()
        self.driver.save_failure.assert_not_called()

    def test_stop_during_delay_or_before_start_is_cooperative(self):
        with patch.object(self.stop, "wait", side_effect=lambda _: self.stop.set()):
            result = self.execute(step("delay", "wait", ms=60000), step("click", "click", x=1, y=1))
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(self.execute(step("click", "click", x=2, y=2))["status"], "stopped")
        self.assertFalse(self.driver.mock_calls)

    def test_global_deadline_and_nested_operation_budget(self):
        with patch.object(engine, "MAX_SECONDS", 1), patch.object(self.stop, "wait", side_effect=self.advance):
            result = self.execute(step("a", "wait", ms=60000), step("b", "click", x=1, y=2))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.now, 1)
        self.assertFalse(self.driver.mock_calls)
        with patch.object(engine, "MAX_OPERATIONS", 3):
            result = self.execute(step("loop", "repeat", count=100, steps=[step("do", "hotkey", keys="enter")]))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.driver.hotkey.call_count, 2)

    def test_controller_cannot_modify_validated_steps_during_execution(self):
        payload = flow(step("a", "click", x=-4, y=10))

        def on_event(_):
            payload["steps"][0]["x"] = 0

        engine.run(payload, self.driver, on_event, self.stop)
        self.driver.click.assert_called_once_with(-4, 10, "left")

    def test_driver_error_saves_one_screenshot_without_disclosing_user_input(self):
        self.driver.text.side_effect = RuntimeError("private value")
        result = self.execute(step("a", "text", text="private value"), capture_failure=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("已保存", result["message"])
        self.assertNotIn("private", str(self.events))
        self.driver.save_failure.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
