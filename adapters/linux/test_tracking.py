import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from . import chat, feishu, ledger, tracking


def answer(*args):
    return json.dumps(dict(role="assistant", goal="", constraints="", decisions="",
                           draft="clear", reply="synthetic-output"))


class Tracking(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        (self.path / "chat-model").write_text("test/model")
        self.chat = chat.Conversation(self.path, Mock(side_effect=answer))
        self.ledger = Mock()
        self.db = self.path / "tracking.sqlite"
        self.tracker = tracking.Tracker(self.db, self.ledger)
        self.tracker.initialize()
        self.ledger.reset_mock()
        gateway = patch.object(chat, "approved_gateway", return_value=("a", "b"))
        self.approval = gateway.start()
        self.addCleanup(gateway.stop)

    def turn(self, text):
        return self.tracker.handle(text, self.chat)

    def rows(self):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT * FROM tasks").fetchall()

    def test_only_explicit_protected_generation(self):
        for text in ["跟踪任务", "任务状态 invalid", "草拟一个邀请", "解释跟踪任务：这条命令",
                     "跟踪任务：密码是占位符", "跟踪任务：菜单", "菜单", "任务状态 T" + "a"*32]:
            self.turn(text)
        self.approval.return_value = None
        self.assertIn("未", self.turn("跟踪任务：42+17=?"))
        self.assertFalse(self.rows())
        self.assertFalse(self.ledger.mock_calls)
        self.assertEqual(self.chat.engine.call_count, 2)

    def test_dedupe_and_minimal_state(self):
        self.ledger.sync.return_value = "completed"
        replies = []
        for event in ("a", "b"):
            feishu.deliver((event, "om_fixture", "跟踪任务：synthetic-input"),
                           self.path / "seen", lambda _, s: replies.append(s), self.chat, self.tracker)
        (number, timestamp, status), = self.rows()
        self.assertEqual(status, "completed")
        self.assertIsInstance(timestamp, int)
        self.assertIn(number, replies[0])
        self.assertEqual(len(replies), 1)
        self.chat.engine.assert_called_once()
        self.ledger.sync.assert_called_once_with(number, "completed")
        for marker in (b"synthetic-input", b"synthetic-output", b"om_fixture"):
            self.assertNotIn(marker, self.db.read_bytes())
        self.ledger.sync.side_effect = TimeoutError
        self.assertNotIn("已完成", self.turn("任务状态 " + number))
        self.assertEqual(self.turn("正常问题"), "synthetic-output")

    def test_ambiguous_write_recovery_and_interruption(self):
        self.ledger.sync.side_effect = TimeoutError
        self.assertIn("待核对", self.turn("跟踪任务：synthetic-input"))
        (number, _, state), = self.rows()
        self.assertEqual(state, "pending_completed")
        tracker = tracking.Tracker(self.db, self.ledger)
        interrupted = tracker.begin()
        self.ledger.sync.side_effect = lambda _, status: status
        tracker.interrupt_stale()
        tracker.reconcile()
        self.assertEqual({n: s for n, _, s in self.rows()}, {number: "completed", interrupted: "failed"})
        self.chat.engine.assert_called_once()

    def test_model_timeout_and_missing_db(self):
        self.chat.engine.side_effect = subprocess.TimeoutExpired("fixture", 1)
        self.ledger.sync.return_value = "failed"
        self.assertIn("失败", self.turn("跟踪任务：synthetic-input"))
        self.assertEqual(self.rows()[0][-1], "failed")
        self.db.unlink()
        self.assertIn("未", self.turn("跟踪任务：synthetic-input"))
        self.assertFalse(self.db.exists())
        self.chat.engine.assert_called_once()
        self.assertIn("切回自动", self.turn("菜单"))

    def test_no_untrusted_or_unverified_success(self):
        self.ledger.sync.return_value = "failed"
        self.assertIn("待核对", self.turn("跟踪任务：synthetic-input"))
        self.db.chmod(0o644)
        self.assertIn("未调用模型", self.turn("跟踪任务：synthetic-input"))
        self.chat.engine.assert_called_once()
        self.assertEqual(self.turn("普通问答"), "synthetic-output")


class Resident(unittest.TestCase):
    @patch.object(ledger, "_cli")
    def test_unrelated_coordinator_and_invalid_inputs(self, cli):
        client = ledger.Ledger()
        with self.assertRaises(ValueError):
            client.sync("--invalid", "completed")
        cli.assert_not_called()
        cli.return_value = {"truncated": False, "terminals": [{"connected": True, "title": "other"}]}
        with self.assertRaises(ValueError):
            client._coordinator({"id": "sample"})
        cli.assert_called_once()

    @patch.object(ledger, "_cli")
    def test_duplicate_or_conflicting_rows_never_completed_or_rewritten(self, cli):
        number = "T" + "a" * 32
        row = dict(spec=number, run_id="r", status="failed", task_title=number,
                   display_name=number, result=None, deps="[]", parent_id=None)
        for records in ([row, row], [row], [dict(row, result="unexpected", status="completed")], []):
            cli.reset_mock()
            cli.side_effect = [{"runs": [{"objective": ledger.LABEL, "id": "r"}]},
                               dict(runId="r", count=len(records), tasks=records)]
            with self.assertRaises(ValueError):
                ledger.Ledger().sync(number, "completed", readonly=True)
            self.assertEqual(cli.call_count, 2)
