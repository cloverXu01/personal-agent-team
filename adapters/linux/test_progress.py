import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from . import chat, feishu, tracking
from .test_pmo import CFG, event
from .test_team import response


class Progress(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / "chat-model").write_text("test/first")
        self.engine = Mock(return_value=response("ok"))
        self.bot = chat.Conversation(self.state, self.engine)
        approved = patch.object(chat, "approved_gateway", return_value=("a", "b"))
        approved.start()
        self.addCleanup(approved.stop)

    def test_single_and_unknown(self):
        for query in ("有哪些模型可用？", "各角色分别用什么模型", "列出可用型号", "Which models are available?"):
            answer = self.bot.answer(query)
            self.assertIn("唯一", answer)
            self.assertIn("test/first", answer)
        self.assertIn("监督员", self.bot.answer("查看各角色"))
        self.assertIn("未", self.bot.answer("把监督员切到 other/unknown"))
        self.assertIn("未", self.bot.answer("这次让架构师用 other/unknown：拟稿"))
        self.engine.assert_not_called()
        self.bot.answer("请架构师帮我做个方案")
        self.assertEqual(self.engine.call_args.args[1], "architect")
        self.bot.answer("这次让研究员用 test/first：列出依据")
        self.assertEqual(self.engine.call_args.args[:2], ("test/first", "research"))
        self.bot.answer("再补一条")
        self.assertEqual(self.engine.call_args.args[1], "architect")
        self.bot.answer("换题")
        self.assertIsNone(self.bot.role)

    def test_plain_language_is_not_a_switch_or_a_downgrade(self):
        self.assertIn("架构师", self.bot.answer("切换到架构师"))
        self.assertEqual(self.bot.role, "architect")
        for query in ("监督员用的是什么模型？", "各角色的默认模型是什么？"):
            self.assertIn("test/first", self.bot.answer(query))
        for bad in ("这次临时用 other/unknown：任务", "切换模型到 unknown", "让助理用 other/unknown：摘要",
                    "这次用 test/first：@Codex 任务", "这次用 test/first：密码为示例"):
            self.assertIn("未", self.bot.answer(bad))
        self.engine.assert_not_called()
        for text in ("@助理 用一句话总结排期", "请架构师用一句话总结排期", "这次用研究员：列出三条依据"):
            self.assertEqual(self.bot.answer(text), "ok")
        self.assertEqual([c.args[1] for c in self.engine.call_args_list], ["assistant", "architect", "research"])
        self.assertEqual(self.bot.role, "architect")

    def test_pinned_catalog_no_cross_provider_or_stale_route(self):
        policy = self.state / "protected-chat.json"
        policy.write_text("fixture")
        path = self.state / "protected-models.json"
        config = {"approval": hashlib.sha256(policy.read_bytes()).hexdigest(),
                  "models": {"Review-2": "test/second"}}
        path.write_text(json.dumps(config))
        path.chmod(0o600)
        self.assertIn("Review-2", self.bot.answer("你能用哪些模型？"))
        self.assertIn("Review-2", self.bot.answer("本话题让监督员用 Review-2"))
        self.assertIn("Review-2", self.bot.answer("监督员用什么模型？"))
        self.assertNotIn("唯一", self.bot.answer("@助理"))
        for bad in ({"Review-2": "external/second"}, {"-bad": "test/second"},
                    {"Review-2": "test/first"}, {"Review-2": "test/new?value"}):
            path.write_text(json.dumps(dict(config, models=bad)))
            self.assertIn("未调用", self.bot.answer("协作：验算"))
        path.write_text(json.dumps(config))
        path.chmod(0o644)
        self.assertIn("未调用", self.bot.answer("协作：验算"))
        path.chmod(0o600)
        policy.write_text("new gate")
        self.assertIn("未调用", self.bot.answer("协作：验算"))
        path.unlink()
        self.assertIn("未调用", self.bot.answer("协作：验算"))
        self.engine.assert_not_called()
        self.bot.answer("切回自动")
        self.assertEqual(self.bot.answer("起草"), "ok")

    def test_model_selector_and_approved_wire_aliases(self):
        with patch.object(chat, "catalog", return_value={
                "test/first": ("a", "b"), "Review-2.1-Local": ("a", "b", "test/review-2.1")}):
            for name in ("Review-2.1-Local", "REVIEW 2.1", "test/review-2.1"):
                self.assertEqual(self.bot.answer(f"这次用 {name}：列要点"), "ok")
                self.assertEqual(self.engine.call_args.args[0], "Review-2.1-Local")
            self.assertIn("未切换或调用", self.bot.answer("这次用 REVIEW 2.9：列要点"))
            self.assertEqual(self.engine.call_count, 3)

    def test_two_synthetic_models_review_revision_and_reset(self):
        with patch.object(chat, "catalog", return_value={"test/first": ("a","b"), "test/second": ("c","d")}):
            self.assertIn("test/second", self.bot.answer("本话题让监督员用 test/second"))
            self.bot.answer("@PMO")
            self.engine.side_effect = [response("old"), '{"verdict":"revise","note":"fix"}', response("new")]
            result = self.bot.answer("协作：示例")
            self.assertNotIn("同模型", result)
            self.assertEqual([c.args[:2] for c in self.engine.call_args_list],
                             [("test/first","pmo"), ("test/second","supervisor"), ("test/first","pmo")])
            self.engine.side_effect = None
            self.bot.answer("这次用 test/second：摘要")
            self.assertEqual(self.engine.call_args.args[:2], ("test/second","pmo"))
            self.bot.answer("继续写")
            self.assertEqual(self.engine.call_args.args[:2], ("test/first","pmo"))
            self.bot.answer("监督员切回自动")
            self.assertFalse(self.bot.routes)
            self.bot.answer("把 PMO 切到 test/second")
            self.assertTrue(self.bot.routes)
            self.bot.expire(float("inf"))
            self.assertFalse(self.bot.routes)
            self.assertIsNone(self.bot.role)
            self.bot.answer("本话题让监督员用 test/second")
            self.bot.answer("切回自动")
            self.assertFalse(self.bot.routes)

    @unittest.skipUnless(importlib.util.find_spec("lark_oapi"), "optional Feishu SDK")
    def test_sdk_busy(self):
        from lark_oapi.api.im.v1.resource.message import Message
        entered, release = threading.Event(), threading.Event()

        def slow(model, role, question, context):
            if role == "supervisor":
                entered.set()
                release.wait(6)
                raise TimeoutError
            return response("confidential-fixture")

        self.engine.side_effect = slow
        with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError):
            send.return_value.success.return_value = True
            box = feishu.Inbox(self.state / "seen", self.bot, tracking.Tracker(self.state / "unused"))
            client, reply = feishu.build(CFG, box.submit)
            box.start(reply)
            dispatch = client._event_handler._do_without_validation

            def turn(i, text, other=False):
                fixture = event()
                fixture["header"]["event_id"] = f"fixture{i}"
                msg = fixture["event"]["message"]
                msg["message_id"] = f"om_fixture{i}"
                msg["content"] = json.dumps({"text": text})
                if other:
                    fixture["event"]["sender"]["sender_id"]["open_id"] = "ou_other"
                dispatch(json.dumps(fixture).encode())

            def replies(i):
                return [c.args[0].request_body for c in send.call_args_list
                        if c.args[0].message_id == f"om_fixture{i}"]

            try:
                turn(0, "进度", True)
                turn(1, "@助理 @监督员 synthetic-input")
                turn(1, "@助理 @监督员 synthetic-input")
                self.assertTrue(entered.wait(3))
                self.assertEqual(len(replies(1)), 1)
                self.assertFalse(replies(0))
                turn(2, "现在进度如何？")
                turn(3, "还在线吗？")
                turn(3, "还在线吗？")
                box.incoming.join()
                self.assertFalse(release.is_set())
                for i in (2,3):
                    self.assertEqual(len(replies(i)), 1)
                    for field in ("在线", "复核", "监督员", "test/first", "等待", "秒", "最近"):
                        self.assertIn(field, replies(i)[0].content)
                release.set()
                box.work.join()
                self.assertEqual(self.engine.call_count, 2)
                self.assertEqual(len(replies(1)), 2)
                self.assertNotEqual(replies(1)[0].uuid, replies(1)[1].uuid)
                self.assertIn("超时", replies(1)[1].content)
                turn(4, "进度")
                box.incoming.join()
                self.assertIn("超时", replies(4)[0].content)
                self.engine.side_effect = None
                turn(5, "这次让研究员用 test/first：举出一个例子")
                turn(6, "再补一个例子")
                box.incoming.join()
                box.work.join()
                self.assertEqual([c.args[1] for c in self.engine.call_args_list[-2:]], ["research", "assistant"])
                self.assertEqual([len(replies(i)) for i in (5, 6)], [1, 1])
                for secret in ("synthetic-input", "confidential-fixture"):
                    self.assertNotIn(secret, str(send.call_args_list))
                    self.assertNotIn(secret.encode(), (self.state / "seen").read_bytes())
            finally:
                release.set()
                box.close()
            reopened = feishu.Inbox(self.state / "seen", chat.Conversation(self.state), None)
            self.assertNotIn("超时", reopened.activity.describe())
            self.assertFalse(feishu.claim(self.state / "seen", "fixture1", "om_fixture1", int(time.time())))
