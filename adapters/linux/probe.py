"""Opt-in synthetic check: actual SDK parsing + model; no listener or outbound reply."""
import json
import logging
import random
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

from . import chat, feishu
from .test_pmo import CFG, event


def main():
    from lark_oapi.api.im.v1.resource.message import Message

    model = chat.Conversation().configured_model()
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
        conversation = chat.Conversation(state)
        pending = []
        db = state / "seen.sqlite"
        # Never start the websocket. Even an unexpected SDK send is intercepted.
        with patch.object(Message, "reply") as send, patch("socket.socket.connect",
                                                          side_effect=RuntimeError):
            send.return_value.success.return_value = True
            client, reply = feishu.build(CFG, pending.append)
            dispatch = client._event_handler._do_without_validation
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
    print("PASS: synthetic SDK event, owner filter, deduplication, real arithmetic, intercepted reply.")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception:
        raise SystemExit("FAIL: check SDK, model access and synthetic answer; no message sent.")
