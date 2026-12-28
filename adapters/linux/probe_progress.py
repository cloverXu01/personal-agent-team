"""Synthetic SDK callbacks, real protected calls, all replies intercepted."""
import json
import logging
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from . import chat, feishu, tracking
from .probe_team import require
from .test_pmo import CFG, event


def exercise(tmp, *, dual=False):
    from lark_oapi.api.im.v1.resource.message import Message

    config = Path.home() / ".local/share/personal-agent-team/app/.local"
    if dual and (chat.team.ROOT / ".local/protected-models.json").is_file():
        config = chat.team.ROOT / ".local"
    bot = chat.Conversation(config, memory_state=tmp)
    model = bot.configured_model()
    gateway = chat.approved_gateway(config, model)
    require(gateway)
    approved = chat.catalog(model, gateway, config)
    reviewer = model
    if dual:
        require(len(approved) == 2)
        reviewer = next(m for m in approved if m != model)
    box = feishu.Inbox(tmp / "seen", bot, tracking.Tracker(tmp / "unused"))
    count, minutes = 3 + secrets.randbelow(6), 10 + secrets.randbelow(8)
    started = threading.Event()
    stages, selected = [], []
    invoke = chat.invoke

    def observe(argv, data, env, cwd, timeout):
        selector = argv[argv.index("--model") + 1]
        selected.append(selector)
        require(selector in approved)
        binding = approved[selector]
        require(binding[:2] == gateway)
        require(env["TEAM_WIRE_MODEL"] == (binding[2] if len(binding) == 3 else selector))
        require(argv[argv.index("--fallback") + 1] == "off")
        require(argv[argv.index("--tools") + 1] == "")
        stages.append(cwd)
        started.set()
        return invoke(argv, data, env, cwd, timeout)

    with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError), \
            patch.object(chat, "invoke", side_effect=observe):
        send.return_value.success.return_value = True
        client, reply = feishu.build(CFG, box.submit)
        box.start(reply)

        def turn(i, text):
            fixture = event()
            fixture["header"]["event_id"] = f"fixture{i}"
            msg = fixture["event"]["message"]
            msg["message_id"] = f"om_fixture{i}"
            msg["content"] = json.dumps({"text": text})
            raw = json.dumps(fixture).encode()
            for _ in range(2):
                client._event_handler._do_without_validation(raw)
            box.incoming.join()

        def replies(i):
            return [json.loads(c.args[0].request_body.content)["text"] for c in send.call_args_list
                    if c.args[0].message_id == f"om_fixture{i}"]

        try:
            turn(0, f"本话题让监督员用 {reviewer}")
            turn(1, "各角色分别用什么模型")
            box.work.join()
            require(not stages and reviewer in replies(0)[0] and f"监督员 · {reviewer}" in replies(1)[0])
            turn(2, f"@助理 @监督员 有{count}项，每项{minutes}分钟，无间隔，合计多少分钟？只答阿拉伯数字。")
            require(started.wait(5) and len(replies(2)) == 1)
            start = time.monotonic()
            turn(3, "进度")
            turn(4, "在线吗")
            delay = time.monotonic() - start
            require(delay < 2 and len(replies(2)) == 1)
            for i in (3, 4):
                require(len(replies(i)) == 1 and all(w in replies(i)[0] for w in ("在线", "等待", model, "起草")))
            box.work.join()
            require(len(replies(2)) == 2 and replies(2)[1].splitlines()[0] == str(count * minutes))
            require(all(w in replies(2)[1] for w in ("助理", "监督员", "复核", "秒", model)))
            require(2 <= len(stages) <= 3 and len(set(stages)) == len(stages))
            require(selected == [model, reviewer] + ([model] if len(stages) == 3 else []))
            if dual:
                require(reviewer in replies(2)[1] and "同模型" not in replies(2)[1])
                turn(5, "切回自动")
                turn(6, f"这次用 {reviewer}：{count}+{minutes} 等于多少？只答数字。")
                box.work.join()
                require(not bot.routes and replies(6)[-1].splitlines()[0].strip() == str(count + minutes))
                turn(7, f"{minutes}-{count} 等于多少？只答数字。")
                box.work.join()
                require(replies(7)[-1].splitlines()[0].strip() == str(minutes - count))
                require(selected[-2:] == [reviewer, model])
                require(len(stages) == len(set(stages)) and all(not cwd.exists() for cwd in stages))
                print("PASS: real role split, isolated one-turn override and return to pinned default.")
            require(not (tmp / "unused").exists())
            print(f"PASS: {len(stages)} approved calls; two in-flight queries in {delay:.3f}s; "
                  "deduplicated ACK and final, no sends.")
        finally:
            box.close()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        require(sys.argv[1:] in (["--synthetic"], ["--synthetic", "--dual"]))
        with tempfile.TemporaryDirectory(dir=chat.RAM) as folder:
            exercise(Path(folder), dual="--dual" in sys.argv)
    except Exception:
        sys.exit("FAIL: synthetic in-flight progress check; no external message sent.")
