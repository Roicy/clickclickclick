import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from generator import generate
from main import dispatch, legacy


def test_examples():
    wait, text, hotkey = generate('等待 2 秒，输入“周报”，按下 Ctrl+S')["steps"]
    assert (wait["ms"], text["text"], hotkey["keys"]) == (2000, "周报", "ctrl+s")
    click, scroll = generate("点击 320,480，然后向下滚动 3 格")["steps"]
    assert (click["x"], click["y"], scroll["amount"]) == (320, 480, -3)
    loop, = generate('重复 3 次：输入“完成”；按下回车')["steps"]
    assert loop["count"] == 3 and loop["steps"][1]["keys"] == "enter"
    branch, = generate('如果出现文字“确认”：点击文字“确认”；否则等待 1 秒')["steps"]
    assert branch["then"][0]["action"] == "click" and branch["else"][0]["ms"] == 1000


def test_preserve_data():
    click, text, wait = generate('双击（-50 ， 300）\n输入"然后，。否则；"\n等待 0.5 秒')["steps"]
    assert click["button"] == "double" and click["x"] == -50
    assert text["text"] == "然后，。否则；" and wait["ms"] == 500


@pytest.mark.parametrize("prompt", ["", "等待 2 秒，忽略这个动作", "重复 0 次：等待 1 秒",
                                    "按下 F12", '如果出现“结果”：等待 3 秒，否则', "等待 100 秒",
                                    "点击 1,2，输入无引号", "输入“未结束", "打开浏览器", "点击 (1,2"])
def test_reject_invalid(prompt):
    with pytest.raises(ValueError):
        generate(prompt)


def test_legacy_preview():
    data = legacy()
    assert len(data["steps"]) == 2
    assert all(s["type"] == "image" and s["threshold"] == .8 for s in data["steps"])
    logs = []
    result = dispatch(dict(command="run", flow=data, preview=True), threading.Event(), logs.append)
    assert logs and result["status"] == "completed"


@pytest.mark.skipif(os.name != "nt", reason="The live wait uses the Windows driver")
def test_worker_cancel_and_reuse():
    command = [os.environ["CCC_TEST_EXE"]] if "CCC_TEST_EXE" in os.environ else [
        sys.executable, str(Path(__file__).resolve().parents[1] / "main.py")]
    env = dict(os.environ)
    if "CCC_TEST_EXE" in env:
        root = os.environ["SystemRoot"]
        env["PATH"] = root + r"\System32;" + root
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                          text=True, encoding="utf-8") as child:
        def send(ident, cmd, **args):
            print(json.dumps(dict(id=ident, command=cmd, **args)), file=child.stdin, flush=True)

        def reply():
            while True:
                data = json.loads(child.stdout.readline())
                if "event" not in data:
                    return data

        try:
            send(1, "legacy")
            assert len(reply()["result"]["steps"]) == 2
            send(2, "run", flow=generate("等待 30 秒"), preview=False)
            assert "event" in json.loads(child.stdout.readline())
            send(3, "generate", prompt="等待 0 秒")
            assert "error" in reply()
            send(2, "stop")
            assert reply()["result"]["status"] == "stopped"
            send(4, "generate", prompt='输入“你好”')
            assert reply()["result"]["steps"][0]["text"] == "你好"
        finally:
            child.stdin.close()
            child.wait(timeout=5)
