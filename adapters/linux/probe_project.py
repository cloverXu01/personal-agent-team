"""No production project or message. Exercise real generic code on a throwaway copy."""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from . import chat, feishu, tracking, workspace
from .probe_team import require
from .test_pmo import CFG, event

TEST = """import json
from pathlib import Path
import unittest
from adapters.offline import Arithmetic
from core.collaboration import run


class Project(unittest.TestCase):
    def test_product(self):
        for op in ('*', '×', 'x'):
            result = run(Arithmetic(), '7' + op + '9', {}, review=True)
            self.assertEqual(result.result.text, '63')
            self.assertEqual(result.receipts[-1].status, 'pass')
        self.assertEqual(json.loads(Path('config/sample.json').read_text())['operators'], ['*','×','x'])
"""


def exercise(tmp):
    from lark_oapi.api.im.v1.resource.message import Message

    config = Path.home() / ".local/share/personal-agent-team/app/.local"
    bot = chat.Conversation(config, memory_state=tmp)
    require(chat.approved_gateway(config, bot.configured_model()))
    folder = tmp / "workspaces/demo"
    initial = {name: Path(name).read_text() for name in ("core/collaboration.py", "adapters/offline.py")}
    initial.update({"tests/unit/test_product.py": TEST, "config/sample.json": '{"operators":["*","×"]}\n'})
    workspace.enroll(tmp, "demo", initial)
    try:
        workspace.enroll(tmp, "demo", {"other.py": "pass"})
    except OSError:
        pass
    else:
        raise ValueError
    require(workspace.snapshot(folder / "files") == initial)
    require(workspace.check({"src/a.ts": "export const a: number = 2;", "lib/b.js": "let v = 0;"}, False))
    require(not workspace.check({"lib/b.js": "let v = ;"}, False))
    require(workspace.check({"config/example.json": "{}"}, False))
    require(not workspace.check({"config/example.json": "{"}, False))
    print("PASS: reviewed bundle, collision refusal, TS/JS and JSON syntax positive/negative.")
    require(not workspace.check(initial, True))
    box = feishu.Inbox(tmp / "seen", bot, tracking.Tracker(tmp / "unused"))
    invoke = chat.invoke
    calls = []

    def inspect(args, data, env, cwd, timeout):
        require(args[args.index("--permission-mode") + 1] == "default")
        require(args[args.index("--tools") + 1] == "" and args[args.index("--fallback") + 1] == "off")
        require("--strict-mcp-config" in args and "--safe-mode" in args)
        require("def execute" not in data and "def run" not in data)
        stream = invoke(args, data, env, cwd, timeout)
        for item in map(json.loads, filter(str.strip, stream.splitlines())):
            if item.get("type") == "tool_call_end" and not item["data"]["is_error"]:
                calls.append(item["data"]["tool"])
        return stream

    with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError), \
            patch.object(chat, "invoke", side_effect=inspect) as observed:
        send.return_value.success.return_value = True
        client, reply = feishu.build(CFG, box.submit)
        box.start(reply)

        def turn(i, text):
            fixture = event()
            fixture["header"]["event_id"] = f"example{i}"
            msg = fixture["event"]["message"]
            msg["message_id"] = f"om_example{i}"
            msg["content"] = json.dumps({"text": text})
            raw = json.dumps(fixture).encode()
            for _ in range(2):
                client._event_handler._do_without_validation(raw)
            box.incoming.join()
            box.work.join()
            answers = [json.loads(c.args[0].request_body.content)["text"] for c in send.call_args_list
                       if c.args[0].message_id == msg["message_id"]]
            require(len(answers) == 2)
            return answers[-1]

        try:
            result = turn(1, "请在项目 demo 里跨文件检索 Arithmetic 和 operators，"
                             "让乘法实现额外支持小写 x，并在示例配置的 operators 末尾追加 x，保留原有运算符，"
                             "仅修改实现和示例配置，运行测试")
            require("未写入" in result and "unittest 通过" in result)
            require(workspace.snapshot(folder / "files") == initial)
            require(calls.count("mcp__project__read") >= 2 and calls.count("mcp__project__propose") == 2)
            require("mcp__project__search" in calls or "mcp__project__list" in calls)
            require(set(bot.proposal["changes"]) == {"adapters/offline.py", "config/sample.json"})
            print("PASS: real protected project lookup, reads and two staged changes; red to green.", flush=True)
            code = bot.proposal["code"]
            require("已写入" in turn(2, "项目 demo：确认应用 " + code))
            require("未写入" in turn(3, "项目 demo：确认应用 " + code))
            require("通过" in turn(4, "项目 demo：运行测试"))
            diff = turn(5, "项目 demo：查看 Git diff")
            require("adapters/offline.py" in diff and "config/sample.json" in diff)
            after = workspace.snapshot(folder / "files")
            require(after["tests/unit/test_product.py"] == TEST)
            require(after["core/collaboration.py"] == initial["core/collaboration.py"])
            require(workspace.snapshot(folder / "base") == initial and observed.call_count == 1)
            require(not bot.proposal and not bot.task and not (tmp / "unused").exists())
            print("PASS: owner confirmation, atomic tree exchange, nested unittest, diff, dedup; no sends.")
        finally:
            box.close()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        require(sys.argv[1:] == ["--synthetic"])
        with tempfile.TemporaryDirectory(dir=chat.RAM) as tmp:
            exercise(Path(tmp))
    except Exception:
        sys.exit("FAIL: synthetic project check. No external replies.")
