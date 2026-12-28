import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import team
from . import pmo, feishu, setup


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_roles(self):
        for key, row in team.ROLES.items():
            meta, text = team.route("＠" + row["names"][0] + "：示例")
            self.assertEqual(key, meta["role"])
            self.assertIn(row["instruction"], team.prompt_for(meta, text))
        for bad in ("", "@助理 @助理 x", "@picode 编码", "@未知 x", "@助理"):
            with self.assertRaises(ValueError):
                team.route(bad)
        self.assertIn("常用方法", team.export_guide())

    def test_followup(self):
        pmo.respond("@Claude Code @架构师", self.root)
        self.assertIn("架构师 / claude", pmo.respond("举例", self.root))
        pmo.respond("切回自动", self.root)
        self.assertIn("助理 / picode", pmo.respond("举例", self.root))
        pmo.respond("@picode 示例", self.root)
        with self.assertRaises(ValueError):
            pmo.respond("开发", self.root)
        self.assertNotIn("示例", (self.root / "memory/selection.json").read_text())

    def test_snapshot(self):
        for section, (_, fields) in pmo.SECTIONS.items():
            self.assertIn("尚未", pmo.respond(section, self.root))
            data = [dict.fromkeys(fields, "示例")]
            pmo.write_json(pmo.snapshot(self.root, section), pmo.validate(section, data))
            self.assertIn("示例", pmo.respond(section + " 示例", self.root))
            self.assertIn("没有匹配", pmo.respond(section + " 未知", self.root))
            with self.assertRaises(ValueError):
                pmo.validate(section, [{"text": "错误"}])

    def test_terminal_model_probe(self):
        (self.root / ".local").mkdir()
        model = self.root / ".local/model-name"
        with patch.object(team, "ROOT", self.root), patch("subprocess.run") as run:
            model.write_text("--invalid")
            with self.assertRaises(SystemExit):
                setup.check_model("picode", self.root)
            run.assert_not_called()
            model.write_text("test/example")
            run.return_value.returncode = 0
            run.return_value.stdout = b"wrong"
            with self.assertRaises(SystemExit):
                setup.check_model("picode", self.root)
            argv = run.call_args.args[0]
            self.assertEqual(argv[argv.index("--fallback") + 1], "off")
            self.assertEqual(argv[argv.index("--tools") + 1], "")

    def test_never_executes(self):
        with patch("subprocess.run", side_effect=AssertionError), patch("team.answer", side_effect=AssertionError):
            for text in ("$(id)", "dispatch", "@codex @工程师 写代码", "转发：@架构师 设计"):
                self.assertIn("未执行", pmo.respond(text, self.root))


CFG = dict(app="cli_synthetic", secret="syntheticFixture", owner="ou_example")


def event():
    return {"schema": "2.0", "header": {"event_id": "event1", "app_id": CFG["app"],
            "event_type": "im.message.receive_v1"}, "event": {
                "sender": {"sender_type": "user", "sender_id": {"open_id": CFG["owner"]}},
                "message": {"chat_type": "p2p", "message_type": "text", "message_id": "om_fake",
                            "create_time": str(int(time.time() * 1000)),
                            "content": json.dumps({"text": "菜单"})}}}


class Channel(unittest.TestCase):
    def test_missing_or_public_config_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "settings"
            with patch.object(feishu, "CONFIG", cfg):
                with self.assertRaises(FileNotFoundError):
                    feishu.config()
                cfg.write_text(json.dumps(CFG))
                cfg.chmod(0o644)
                with self.assertRaises(ValueError):
                    feishu.config()
                cfg.chmod(0o600)
                self.assertEqual(feishu.config(), CFG)

    def test_reject(self):
        for path, value in [
                ("header.app_id", "cli_other"), ("header.event_id", ""),
                ("event.sender.sender_id.open_id", "ou_other"),
                ("event.sender.sender_type", "app"), ("event.message.chat_type", "group"),
                ("event.message.message_type", "post"), ("event.message.message_id", None),
                ("event.message.create_time", "0"), ("event.message.content", "{"),
                ("event.message.content", json.dumps({"text": "a" * 4097}))]:
            data = event()
            node = data
            *keys, field = path.split(".")
            for key in keys:
                node = node[key]
            node[field] = value
            obj = json.loads(json.dumps(data), object_hook=lambda x: SimpleNamespace(**x))
            self.assertIsNone(feishu.parse(obj, CFG, time.time()), path)

    def test_dedup_survives_reopen_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pmo, "ask", return_value="ok"):
            db = Path(tmp) / "cache"
            calls = []

            def fail(mid, text):
                calls.append((mid, text))
                raise TimeoutError

            with self.assertRaises(TimeoutError):
                feishu.deliver(("ev", "om_fake", "raw-text"), db, fail)
            for ev, mid in [("ev", "om_other"), ("duplicate", "om_fake")]:
                feishu.deliver((ev, mid, "raw-text"), db, fail)
            self.assertEqual(calls, [("om_fake", "ok")])
            self.assertNotIn(b"om_fake", db.read_bytes())
            self.assertNotIn(b"raw-text", db.read_bytes())

    @unittest.skipUnless(importlib.util.find_spec("lark_oapi"), "optional Feishu SDK")
    def test_sdk_no_network(self):
        from lark_oapi.api.im.v1.resource.message import Message
        received = []
        with patch("socket.socket.connect", side_effect=AssertionError):
            client, reply = feishu.build(CFG, received.append)
            client._event_handler._do_without_validation(json.dumps(event()).encode())
            self.assertEqual(received, [("event1", "om_fake", "菜单")])
            with patch.object(Message, "reply") as send:
                send.return_value.success.return_value = True
                reply("om_fake", "合成")
                req = send.call_args.args[0]
                self.assertEqual(req.message_id, "om_fake")
                self.assertEqual(json.loads(req.request_body.content)["text"], "合成")
