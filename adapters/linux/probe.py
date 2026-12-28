"""Opt-in synthetic check: actual SDK parsing + model; no listener or outbound reply."""
import json
import logging
import random
from pathlib import Path
import tempfile
import time
from unittest.mock import Mock, patch

from . import chat, feishu
from .test_pmo import CFG, event


def main():
    from lark_oapi.api.im.v1.resource.message import Message

    owner = chat.Conversation()
    model = owner.configured_model()
    gateway = chat.approved_gateway(owner.state, model)
    if (owner.state / "protected-chat.json").exists() and not gateway:
        raise ValueError
    if not model:
        raise ValueError
    left, right = random.sample(range(101, 999), 2)
    payload = event()
    message = payload["event"]["message"]
    message["content"] = json.dumps({"text": f"{left}+{right}=?"})
    raw = json.dumps(payload).encode()
    with tempfile.TemporaryDirectory(dir=chat.RAM) as tmp:
        state = Path(tmp)
        (state / "chat-model").write_text(model)
        if gateway:
            policy = state / "protected-chat.json"
            policy.write_text(json.dumps(dict(model=model, cli=chat.picode_digest(),
                                              origin=gateway[0], bootstrap=gateway[1])))
            policy.chmod(0o600)
        conversation = chat.Conversation(state)
        pending = []
        db = state / "seen.sqlite"
        # Never start the websocket. Even an unexpected SDK send is intercepted.
        with patch.object(Message, "reply") as send, patch("socket.socket.connect",
                                                          side_effect=RuntimeError):
            send.return_value.success.return_value = True
            client, reply = feishu.build(CFG, pending.append)
            dispatch = client._event_handler._do_without_validation
            # Even a routing regression must not send these fixtures to the model.
            local = chat.Conversation(state, Mock(side_effect=AssertionError))
            for i, (text, expected) in enumerate([
                    ("有哪些 agent 和可用型号？", model), ("那怎么换？", "切回自动"),
                    ("@PMO", "PMO"), ("Which engine is selected?", "当前角色：PMO"),
                    ("公开问 密码为占位符", "未转发"), ("切回自动", "已切回自动")]):
                fixture = event()
                fixture["header"]["event_id"] = f"local{i}"
                incoming = fixture["event"]["message"]
                incoming["message_id"] = f"om_local{i}"
                incoming["content"] = json.dumps({"text": text})
                dispatch(json.dumps(fixture).encode())
                if len(pending) != 1:
                    raise ValueError
                feishu.deliver(pending.pop(), state / "local.sqlite", reply, local)
                request = send.call_args.args[0]
                if (request.message_id != incoming["message_id"] or local.outcome != "local"
                        or expected not in json.loads(request.request_body.content)["text"]):
                    raise ValueError
            local.engine.assert_not_called()
            send.reset_mock()
            dispatch(raw)
            dispatch(raw)
            payload["event"]["sender"]["sender_id"]["open_id"] = "ou_rejected"
            dispatch(json.dumps(payload).encode())
            if len(pending) != 2:
                raise ValueError
            for item in pending:
                feishu.deliver(item, db, reply, conversation)
            if send.call_count != 1 or feishu.receipts(db) != {"generated:accepted": 1}:
                raise ValueError
            req = send.call_args.args[0]
            result = json.loads(req.request_body.content)["text"]
            if (req.message_id != message["message_id"] or not result.startswith("【助理 · PiCode / ")
                    or model not in result or str(left + right) not in result.split("\n", 1)[1]):
                raise ValueError
            if message["content"].encode() in db.read_bytes() or result.encode() in db.read_bytes():
                raise ValueError
            if gateway:
                minutes = random.randint(11, 29)
                tasks = random.randint(3, 7)
                for i, (text, expected) in enumerate([
                        ("清除上下文", "已清除"),
                        (f"模拟评审排期，{tasks} 份提案，每份 {minutes} 分钟，共多少分钟？请用阿拉伯数字。",
                         str(tasks * minutes)),
                        ("再加两份，每份时长不变，总计多少分钟？请用阿拉伯数字。", str((tasks + 2) * minutes))]):
                    fixture = event()
                    fixture["header"]["event_id"] = f"work{i}"
                    incoming = fixture["event"]["message"]
                    incoming["message_id"] = f"om_work{i}"
                    incoming["content"] = json.dumps({"text": text})
                    dispatch(json.dumps(fixture).encode())
                    feishu.deliver(pending.pop(), db, reply, conversation)
                    request = send.call_args.args[0]
                    output = json.loads(request.request_body.content)["text"]
                    if (request.message_id != incoming["message_id"] or expected not in output.split("\n", 1)[-1]
                            or (i and conversation.outcome != "generated")):
                        raise ValueError
                if send.call_count != 4 or feishu.receipts(db) != {"generated:accepted": 3, "local:accepted": 1}:
                    raise ValueError
                print("PASS: protected work question and implicit follow-up, intercepted replies.")
    print("PASS: local capabilities, privacy, synthetic SDK event, owner filter, deduplication, real arithmetic, intercepted reply.")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception:
        raise SystemExit("FAIL: check SDK, model access and synthetic answer; no message sent.")
