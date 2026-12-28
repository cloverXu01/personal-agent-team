"""Opt-in: writes three opaque receipts to the resident service. No Feishu network."""
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch

from . import chat, feishu, ledger, tracking
from .ledger import require
from .test_pmo import CFG, event

STATE = Path.home() / ".local/share/personal-agent-team/app/.local"


def exercise(tmp):
    from lark_oapi.api.im.v1.resource.message import Message

    conversation = chat.Conversation(STATE, memory_state=tmp)
    require(chat.approved_gateway(STATE, conversation.configured_model()))
    store = tmp / "tracking.sqlite"
    seen = tmp / "seen.sqlite"
    tracker = tracking.Tracker(store)
    tracker.initialize()
    run, = tracker.ledger._runs()
    rid = run["id"]

    def records():
        return ledger._cli("orchestration", "task-list", "--run", rid, "--full")["tasks"]

    before = len(records())
    pending = []
    with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError):
        send.return_value.success.return_value = True
        client, reply = feishu.build(CFG, pending.append)
        dispatch = client._event_handler._do_without_validation

        def turn(text):
            i = send.call_count
            fixture = event()
            fixture["header"]["event_id"] = f"fixture{i}"
            incoming = fixture["event"]["message"]
            incoming["message_id"] = f"om_fixture{i}"
            incoming["content"] = json.dumps({"text": text})
            raw = json.dumps(fixture).encode()
            fixture["event"]["sender"]["sender_id"]["open_id"] = "ou_rejected"
            dispatch(json.dumps(fixture).encode())
            require(not pending)
            dispatch(raw)
            dispatch(raw)
            require(len(pending) == 2)
            while pending:
                feishu.deliver(pending.pop(0), seen, reply, conversation, tracker)
            require(send.call_count == i + 1)
            return json.loads(send.call_args.args[0].request_body.content)["text"]

        def number(reply):
            return ledger.NUMBER.search(reply)[0]

        marker = "fixture-" + secrets.token_hex(6)
        conversation.engine = Mock(side_effect=ValueError)
        turn("给我一份邀请草稿")
        turn("菜单")
        turn("跟踪任务：密码是占位符")
        turn("任务状态 T" + "0" * 32)
        conversation.engine.assert_called_once()
        require(len(records()) == before)
        conversation.engine = None
        count, minutes = 3 + secrets.randbelow(6), 14 + secrets.randbelow(14)
        question = f"跟踪任务：模拟排期 {marker}，{count}项各{minutes}分钟，共多少分钟？只答阿拉伯数字。"
        output = turn(question)
        require(output.splitlines()[0].strip() == str(count * minutes) and "文字生成已完成" in output)
        good = number(output)
        require("文字生成已完成" in turn("任务状态 " + good))
        conversation.engine = Mock(side_effect=subprocess.TimeoutExpired("fixture", 1))
        failed = turn("跟踪任务：模拟模型超时")
        require("生成失败" in failed and "已完成" not in failed)
        bad = number(failed)

        original = ledger._cli

        def lose_ack(*args):
            result = original(*args)
            if args[:2] == ("orchestration", "task-create"):
                raise TimeoutError
            return result

        with patch.object(ledger, "_cli", side_effect=lose_ack):
            uncertain = turn("跟踪任务：模拟丢失回执")
            require("待核对" in uncertain and "已完成" not in uncertain)
        lost = number(uncertain)
        tracker = tracking.Tracker(store)
        tracker.interrupt_stale()
        tracker.reconcile()
        require("生成失败" in turn("任务状态 " + lost))
        require(conversation.engine.call_count == 2)
        expected = {good: "completed", bad: "failed", lost: "failed"}
        rows = records()
        require(len(rows) == before + 3)
        for key, status in expected.items():
            require(tracker.ledger.sync(key, status, readonly=True) == status)
        with sqlite3.connect(store) as db:
            require([x[1] for x in db.execute("PRAGMA table_info(tasks)")] == ["number", "updated", "state"])
            require(dict(db.execute("SELECT number,state FROM tasks")) == expected)
        for fragment in (marker, question, output, CFG["owner"], "ou_rejected", "om_fixture"):
            require(fragment.encode() not in store.read_bytes() + seen.read_bytes())
            require(fragment not in json.dumps(rows, ensure_ascii=False))
        print("PASS: protected arithmetic, SDK owner, dedup, no implicit tasks, intercepted replies.")
        print("PASS: timeout, lost create acknowledgement, reopen, unique resident readback, metadata only.")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        require(sys.argv[1:] == ["--synthetic"])
        with tempfile.TemporaryDirectory(dir=chat.RAM) as folder:
            exercise(Path(folder))
    except Exception:
        sys.exit("FAIL: inspect approval, SDK, protected model and resident ledger; no message sent.")
