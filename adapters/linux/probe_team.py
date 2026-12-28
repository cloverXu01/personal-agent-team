"""Synthetic SDK workflow; never connect a listener or read the owner's facts or ledger."""
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from . import chat, feishu, preferences, tracking
from .test_pmo import CFG, event


def require(condition):
    if not condition:
        raise ValueError


def exercise(tmp):
    from lark_oapi.api.im.v1.resource.message import Message

    config = Path.home() / ".local/share/personal-agent-team/app/.local"

    def new():
        return chat.Conversation(config, memory_state=tmp)

    bot = new()
    require(chat.approved_gateway(config, bot.configured_model()))
    tracker = tracking.Tracker(tmp / "unused")
    pending = []
    marker = "draft" + secrets.token_hex(6)
    count = 4 + secrets.randbelow(5)
    minutes = 12 + secrets.randbelow(12)
    total = count * minutes
    phases, directories = [], []
    generate, invoke = chat.generate, chat.invoke

    def observe(argv, data, env, cwd, timeout):
        require(cwd not in directories and cwd.parent.parent == chat.RAM)
        require(not any(cwd.iterdir()) and Path(env["HOME"]) == cwd.parent)
        require(argv[argv.index("--tools") + 1] == "" and argv[argv.index("--fallback") + 1] == "off")
        require("--strict-mcp-config" in argv and "--safe-mode" in argv and 0 < timeout <= 40)
        directories.append(cwd)
        return invoke(argv, data, env, cwd, timeout)

    def perturb(model, role, question, context, gateway, **opts):
        stage = opts["stage"]
        phases.append(stage)
        if stage != "draft":
            require(not context and marker not in question)
            require(json.loads(question)["初稿"] == str(total + 1))
        else:
            require(marker in str(context))
        raw = generate(model, role, question, context, gateway, **opts)
        if stage == "draft":
            # Controlled fault after successful real generation, before the handoff.
            data = json.loads(raw)
            require(data["reply"].strip() == str(total))
            data["reply"] = str(total + 1)
            return json.dumps(data)
        return raw

    with patch.object(Message, "reply") as send, patch("socket.socket.connect", side_effect=AssertionError):
        send.return_value.success.return_value = True
        client, reply = feishu.build(CFG, pending.append)
        dispatch = client._event_handler._do_without_validation

        def turn(text):
            i = send.call_count
            fixture = event()
            fixture["header"]["event_id"] = f"fixture{i}"
            message = fixture["event"]["message"]
            message["message_id"] = f"om_fixture{i}"
            message["content"] = json.dumps({"text": text})
            raw = json.dumps(fixture).encode()
            fixture["event"]["sender"]["sender_id"]["open_id"] = "ou_other"
            dispatch(json.dumps(fixture).encode())
            require(not pending)
            dispatch(raw)
            dispatch(raw)
            require(len(pending) == 2)
            while pending:
                feishu.deliver(pending.pop(0), tmp / "seen", reply, bot, tracker)
            require(i + 1 == send.call_count)
            return json.loads(send.call_args.args[0].request_body.content)["text"]

        def save(text):
            prompt = turn(text)
            confirmation = re.search("「(确认保存 [0-9a-f]{6})」", prompt)
            require(confirmation and "已保存" in turn(confirmation[1]))

        turn("@助理")  # Pin before seeding: a real role change clears the previous summary.
        bot.task = {"goal": "合成测试", "decisions": "仅供起草者的标记：" + marker}
        bot.task_until = time.monotonic() + 120
        with patch.object(chat, "generate", side_effect=perturb), patch.object(chat, "invoke", side_effect=observe):
            output = turn(f"@助理 @监督员 合成排期：共{count}项，每项{minutes}分钟，无间隔。"
                          "求总分钟数，只答阿拉伯数字，不带单位。")
        require(phases == ["draft", "review", "revise"] and len(directories) == 3)
        require(all(not path.parent.exists() for path in directories))
        require(output.splitlines()[0] == str(total) and "已修订" in output)
        print("PASS: three protected calls, isolated handoff, controlled error corrected, no duplicate.")

        stub = json.dumps(dict(role="assistant", goal="", constraints="", decisions="",
                               draft="clear", reply="unverified-fixture"))
        with patch.object(chat, "generate", side_effect=[stub, TimeoutError()]):
            failed = turn("协作：合成复核超时样例")
            require(bot.outcome == "timeout" and "复核超时" in failed and "unverified-fixture" not in failed)
        print("PASS: simulated review timeout withheld the draft and reported failure.")

        save(f"记住：晨会决定为每人发言{minutes}分钟")
        save("记住：周报偏好为先写结论")
        # A fresh interpreter must recover only confirmed state, not a live candidate.
        reopened = subprocess.run([sys.executable, "-B", "-s", "-c",
                                    "from adapters.linux.preferences import Preferences; import sys; "
                                    "p=Preferences(sys.argv[1]); "
                                    "sys.exit(int(len(p.store.read())!=2 or p.pending is not None))",
                                    str(tmp)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=5)
        require(reopened.returncode == 0)
        bot = new()
        require("先写结论" in turn("查看周报记忆"))
        with patch.object(chat, "generate", wraps=generate) as model:
            result = turn(f"晨会有{count}人，按已定的每人发言时长，无间隔，共多少分钟？只答阿拉伯数字。")
            require(model.call_count == 1 and str(total) == result.strip())
            require("先写结论" not in str(model.call_args.args[3]))
        save("把晨会决定改为每人发言五分钟")
        files = preferences.Files(tmp)
        files.export()
        copy = preferences.Files(tmp / "migration")
        copy.root.mkdir(mode=0o700, parents=True)
        copy.transfer.write_bytes(files.transfer.read_bytes())
        copy.transfer.chmod(0o600)
        copy.restore()
        require(copy.read() == files.read())
        require("已忘记" in turn("忘记晨会决定") and not bot.task and not files.transfer.exists())
        bot = new()
        require("五分钟" not in turn("查看长期记忆"))
        require(not tracker.path.exists() and marker.encode() not in (tmp / "seen").read_bytes())
        print("PASS: owner-only SDK, scoped recall, reopen, edit, transfer, forget, intercepted sends.")


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        require(sys.argv[1:] == ["--synthetic"])
        with tempfile.TemporaryDirectory(dir=chat.RAM) as folder:
            exercise(Path(folder))
    except Exception:
        sys.exit("FAIL: synthetic collaboration; no external message sent.")
