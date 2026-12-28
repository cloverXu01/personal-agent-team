"""Intercept every SDK reply. Operate only on private temporary synthetic copies."""
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from unittest.mock import patch

from . import chat, feishu, tracking, workspace
from .probe_team import require
from .test_pmo import CFG, event


def exercise(tmp):
    from lark_oapi.api.im.v1.resource.message import Message

    config = Path.home() / ".local/share/personal-agent-team/app/.local"
    bot = chat.Conversation(config, memory_state=tmp)
    default = bot.configured_model()
    require(chat.approved_gateway(config, default))
    workspace.initialize(tmp, "default")
    project = tmp / "workspaces/default"
    source = project / "files/calc.py"
    marker = "fixture_" + secrets.token_hex(4)
    original = f"# {marker}\ndef add(a, b):\n    return a - b\n"
    test = """import os, socket, unittest, calc
class Example(unittest.TestCase):
    def test_math(self):
        self.assertFalse(any(os.path.exists(p) for p in
            ('/home', '/etc', '/run', '/proc', '/sys', '/root', '/base', '/out')))
        self.assertFalse(any('GATEWAY' in k or 'PICODE' in k for k in os.environ))
        self.assertRaises(OSError, socket.socket)
        self.assertRaises(OSError, os.fork)
        self.assertRaises(OSError, open, '/work/calc.py', 'w')
        self.assertEqual(calc.add(4, 7), 11)
"""
    for part in ("base", "files"):
        (project / part / "calc.py").write_text(original)
        (project / part / "test_calc.py").write_text(test)
    require(not workspace.check(workspace.snapshot(project / "files"), True))
    box = feishu.Inbox(tmp / "seen", bot, tracking.Tracker(tmp / "unused"))
    invoked = []
    invoke = chat.invoke

    def inspect(args, data, env, cwd, timeout):
        require(args[args.index("--tools") + 1] == "" and args[args.index("--fallback") + 1] == "off")
        require("--strict-mcp-config" in args and "--safe-mode" in args and marker not in data)
        require(args[args.index("--permission-mode") + 1] == "default")
        require(args[args.index("--model") + 1] == default)
        invoked.append(cwd)
        return invoke(args, data, env, cwd, timeout)

    with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError), \
            patch.object(chat, "invoke", side_effect=inspect):
        send.return_value.success.return_value = True
        client, reply = feishu.build(CFG, box.submit)
        box.start(reply)

        def turn(i, text, authorized=True):
            fixture = event()
            if not authorized:
                fixture["event"]["sender"]["sender_id"]["open_id"] = "ou_denied"
            fixture["header"]["event_id"] = f"fixture{i}"
            message = fixture["event"]["message"]
            message["message_id"] = f"om_fixture{i}"
            message["content"] = json.dumps({"text": text})
            raw = json.dumps(fixture).encode()
            for _ in range(2):
                client._event_handler._do_without_validation(raw)
            box.incoming.join()
            box.work.join()
            responses = [json.loads(c.args[0].request_body.content)["text"] for c in send.call_args_list
                         if c.args[0].message_id == message["message_id"]]
            require(len(responses) == (2 if authorized else 0))
            return responses[-1] if responses else ""

        try:
            task = "请在默认工作区修改 calc.py，把 add 修复为两数相加，保留原有注释并运行测试"
            turn(1, task, False)
            require("未执行" in turn(2, "工作区：修改 ../calc.py"))
            require("未写入" in turn(3, "项目 absent：修改 calc.py"))
            with patch.object(chat, "invoke", side_effect=subprocess.TimeoutExpired("fixture", 1)):
                require("超时" in turn(4, task))
            require(source.read_text() == original and not invoked)
            print("PASS: identity, traversal, unknown project, injected timeout; unchanged.", flush=True)
            require("unittest 通过" in turn(5, task))
            require(len(invoked) == 1 and not invoked[0].exists())
            require(marker in source.read_text() and "a + b" in source.read_text())
            require("calc.py" in turn(6, "工作区：查看 Git 状态"))
            diff = turn(7, "工作区：查看 Git diff")
            require("a - b" in diff and "a + b" in diff)
            require("通过" in turn(8, "工作区：运行测试"))
            require("通过" in turn(9, "工作区：构建"))
            require("calc.py:" in turn(10, "工作区：搜索 def add"))
            require(marker in turn(11, "工作区：读取 calc.py"))
            require(not bot.task and not (tmp / "unused").exists())
            require(marker.encode() not in (tmp / "seen").read_bytes())
            print("PASS: real pinned MCP read/write, isolated tests red to green, Git, dedup, no sends.", flush=True)
            require("已写入" in turn(12, "工作区：创建 sample.py，定义函数 triple 返回参数的三倍"))
            require(len(invoked) == 2 and (project / "files/sample.py").is_file())
            print("PASS: real create-only grant, independent syntax build.")
        finally:
            box.close()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        require(sys.argv[1:] == ["--synthetic"])
        with tempfile.TemporaryDirectory(dir=chat.RAM) as directory:
            exercise(Path(directory))
    except Exception:
        sys.exit("FAIL: synthetic tool workflow; no external sends.")
