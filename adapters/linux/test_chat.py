import json
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch

from . import chat, feishu, pmo


class Conversation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / "chat-model").write_text("test/example")
        self.generate = Mock(return_value="合成答案")
        self.bot = chat.Conversation(self.state, self.generate)

    def test_direct_and_followup(self):
        self.assertIn("合成答案", self.bot.answer("为什么天空是蓝色的？"))
        self.assertEqual(self.generate.call_args.args[1], "assistant")
        self.bot.answer("再简短一点")
        self.assertIn("合成答案", self.generate.call_args.args[3])
        self.bot.answer("清除上下文")
        self.bot.answer("再简短一点")
        self.assertEqual(self.generate.call_count, 2)
        self.bot.answer("你好")
        self.bot.expire(float("inf"))
        self.assertFalse(self.bot.history)

    def test_role_and_no_fallback(self):
        self.bot.answer("@PMO 公开问 怎样安排一次读书会？")
        self.assertEqual(self.generate.call_args.args[1], "pmo")
        self.assertIn("PMO", self.bot.answer("菜单"))
        self.assertIn("未接入", self.bot.answer("@Claude 请回答"))
        self.assertIn("未接入", self.bot.answer("@Codex"))
        self.assertIn("未接入", self.bot.answer("@TraeX"))
        self.assertEqual(self.generate.call_count, 1)
        self.bot.answer("切回自动")
        self.bot.answer("1+2")
        self.assertEqual(self.generate.call_args.args[1], "assistant")
        self.assertFalse(self.generate.call_args.args[3])

    def test_boundaries(self):
        for text in ("请总结这份材料", "内部方案", "公开问 密码是占位符", "公开问 记忆 预算",
                     "公开问 https://example.org", "公开问 $(id)", "公开问 /run demo",
                     "公开问 13800000000", "公开问 口令：示例", "公开问 A\nB", "公开问 工作简报",
                     "公开问 这是我的聊天记录", "@Codex @工程师 改代码", "@未知 你好"):
            self.bot.answer(text)
        with patch.object(pmo, "ask", return_value="本地摘要内容") as read:
            for key in ("工作简报", "知识 示例", "记忆"):
                self.assertEqual(self.bot.answer(key), "本地摘要内容")
            self.assertEqual(read.call_count, 3)
        self.generate.assert_not_called()
        self.bot.answer("公开问 如何组织读书会？")
        self.assertNotIn("本地摘要内容", str(self.generate.call_args))
        self.assertFalse(self.generate.call_args.args[3])

    def test_unconfigured_and_timeout(self):
        (self.state / "chat-model").unlink()
        self.assertIn("未启用", self.bot.answer("你好"))
        self.generate.assert_not_called()
        (self.state / "chat-model").write_text("test/example")
        self.generate.side_effect = subprocess.TimeoutExpired(["private"], 1)
        self.assertIn("超时", self.bot.answer("你好"))
        self.assertFalse(self.bot.history)
        self.generate.side_effect = ValueError("private")
        self.assertNotIn("private", self.bot.answer("你好"))

    def test_receipt_and_no_duplicate_call(self):
        db = self.state / "cache"
        send = Mock()
        item = ("event", "om_example", "公开问 合成算术题")
        for _ in range(2):
            feishu.deliver(item, db, send, self.bot)
        self.generate.assert_called_once()
        send.assert_called_once()
        self.assertEqual(feishu.receipts(db), {"generated:accepted": 1})
        for raw in ("合成算术题", "合成答案", "om_example"):
            self.assertNotIn(raw.encode(), db.read_bytes())

    def test_timeout_is_not_success(self):
        db = self.state / "cache"
        send = Mock()
        self.generate.side_effect = subprocess.TimeoutExpired(["private"], 1)
        item = ("event", "om_timeout", "你好")
        feishu.deliver(item, db, send, self.bot)
        self.assertIn("超时", send.call_args.args[1])
        self.assertEqual(feishu.receipts(db), {"timeout:accepted": 1})
        send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            feishu.deliver(("event2", "om_fail", "菜单"), db, send, self.bot)
        self.assertEqual(feishu.receipts(db)["local:failed"], 1)

    def test_real_process_deadline(self):
        with patch.object(chat, "TIMEOUT", 0.1), self.assertRaises(subprocess.TimeoutExpired):
            chat.invoke([sys.executable, "-c", "import time; time.sleep(5)"], "", {}, self.state)

    def test_cli_protocol(self):
        with patch.object(chat, "invoke") as call:
            def fake(argv, data, env, cwd):
                self.assertNotIn("合成输入唯一标记", str(argv))
                self.assertNotIn("合成输入唯一标记", str(env))
                self.assertIn("合成输入唯一标记", json.loads(data)["message"]["content"])
                self.assertIn("分解交付物", str(argv))
                self.assertEqual(argv[argv.index("--tools") + 1], "")
                self.assertEqual(argv[argv.index("--fallback") + 1], "off")
                self.assertIn("--safe-mode", argv)
                self.assertIn("--strict-mcp-config", argv)
                self.assertNotIn("picode-state", env["PICODE_HOME"])
                return "\n".join(json.dumps(v) for v in [
                    {"type": "system", "model": "test/example", "subtype": "init"},
                    {"type": "assistant_text", "data": {"has_tools": False, "text": "测试"}},
                    {"type": "result", "subtype": "success",
                     "data": {"is_error": False, "result": "测试"}}])
            call.side_effect = fake
            with patch.object(chat, "RAM", self.state):
                self.assertEqual(chat.generate("test/example", "pmo", "合成输入唯一标记", ""), "测试")
                with self.assertRaises(ValueError):
                    chat.generate("other", "pmo", "合成输入唯一标记", "")
