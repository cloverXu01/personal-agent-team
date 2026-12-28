"""Opt-in SDK and model checks using synthetic identities; never start a listener."""
import argparse
import json
import logging
from pathlib import Path
import random
import re
import tempfile
from unittest.mock import Mock, patch

from . import chat, feishu
from .test_pmo import CFG, event


def collaboration(turn, model):
    # A correction must replace the old decision without losing the initial audience.
    summary = turn("这个助手有哪些角色可用，具体接了什么型号？")
    if model not in summary or "PMO" not in summary:
        raise ValueError
    turn("筹备一场面向新同事的线上读书会，全程25分钟，先给个简短安排。")
    turn("补充：不用自我介绍，暂定周二下午三点。")
    turn("改到周四上午十点，其他不变。")
    turn("写一份群邀请草稿，列明时间、对象、时长、形式。不要发送。")
    revised = turn("改成口语化的一句话，保留这四项，数字用阿拉伯数字。")
    if (not all(word in revised for word in ("25", "线上", "10"))
            or not re.search("新同事|新入职|新人|新伙伴", revised)
            or not re.search("周四|星期四|周4|星期4", revised)
            or re.search(r"周二|星期二|已发送|切回自动|PiCode|\n", revised)):
        raise ValueError
    changed = turn("换个话题：用一句话解释为什么会出现彩虹。")
    if "读书会" in changed or "周四" in changed:
        raise ValueError
    turn("清除上下文", "local")
    print("PASS: grounded capabilities, multi-turn constraints, correction, draft, revision and reset.")


def main(extended=False):
    from lark_oapi.api.im.v1.resource.message import Message

    owner = chat.Conversation()
    model = owner.configured_model()
    gateway = chat.approved_gateway(owner.state, model)
    if not model or ((extended or (owner.state / "protected-chat.json").exists()) and not gateway):
        raise ValueError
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
        with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=RuntimeError):
            send.return_value.success.return_value = True
            client, reply = feishu.build(CFG, pending.append)
            dispatch = client._event_handler._do_without_validation

            def turn(text, expected="generated", duplicate=False):
                i = send.call_count
                fixture = event()
                fixture["header"]["event_id"] = f"sample{i}"
                incoming = fixture["event"]["message"]
                incoming["message_id"] = f"om_sample{i}"
                incoming["content"] = json.dumps({"text": text})
                raw = json.dumps(fixture).encode()
                dispatch(raw)
                if duplicate:
                    dispatch(raw)
                    fixture["event"]["sender"]["sender_id"]["open_id"] = "ou_rejected"
                    dispatch(json.dumps(fixture).encode())
                if len(pending) != (2 if duplicate else 1):
                    raise ValueError
                while pending:
                    feishu.deliver(pending.pop(0), db, reply, conversation)
                request = send.call_args.args[0]
                output = json.loads(request.request_body.content)["text"]
                if (send.call_count != i + 1 or conversation.outcome != expected
                        or request.message_id != incoming["message_id"]
                        or incoming["content"].encode() in db.read_bytes()
                        or (len(output) >= 12 and output.encode() in db.read_bytes())):
                    raise ValueError
                return output

            # A regression must not send any of these fixtures to the model.
            conversation.engine = Mock(side_effect=AssertionError)
            for text, expected in [("模型", model), ("菜单", "切回自动"), ("@PMO", "PMO"),
                                   ("菜单", "当前角色：PMO"), ("公开问 密码为占位符", "未转发"),
                                   ("切回自动", "已切回自动")]:
                if expected not in turn(text, "local"):
                    raise ValueError
            conversation.engine.assert_not_called()
            conversation.engine = None
            left, right = random.sample(range(101, 999), 2)
            result = turn(f"{left}+{right}=?", duplicate=True)
            if (result.startswith("【") or str(left + right) not in result
                    or feishu.receipts(db) != {"generated:accepted": 1, "local:accepted": 6}):
                raise ValueError
            print("PASS: local commands, privacy, SDK, owner, deduplication, real arithmetic, intercepted reply.")
            if gateway:
                minutes = random.randint(11, 29)
                tasks = random.randint(3, 7)
                turn("清除上下文", "local")
                if (str(tasks * minutes) not in turn(
                        f"模拟评审排期，{tasks} 份提案，每份 {minutes} 分钟，共多少分钟？请用阿拉伯数字。")
                        or str((tasks + 2) * minutes) not in turn(
                            "再加两份，每份时长不变，总计多少分钟？请用阿拉伯数字。")):
                    raise ValueError
                print("PASS: protected work question and implicit follow-up, intercepted replies.")
            if extended:
                turn("清除上下文", "local")
                collaboration(turn, model)
                if conversation.task or conversation.history:
                    raise ValueError


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dialogue", action="store_true", help="Additional approved-mode task turns")
    try:
        main(parser.parse_args().dialogue)
    except Exception:
        raise SystemExit("FAIL: check SDK, model access and synthetic answer; no message sent.")
