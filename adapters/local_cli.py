"""Single invocation and allowlisted receipt fields for the local CLI adapter."""
import json
from pathlib import Path
import re
import subprocess
import tempfile


def model_id(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value):
        return value
    return None


def usage(result):
    """Prefer provider per-model accounting. Never add a subtotal to its total."""
    fields = {
        "input": ("input_tokens", "inputTokens"),
        "output": ("output_tokens", "outputTokens"),
        "cache_read": ("cached_input_tokens", "cache_read_input_tokens", "cacheReadInputTokens"),
        "cache_write": ("cache_creation_input_tokens", "cacheCreationInputTokens"),
        "reasoning": ("reasoning_output_tokens", "reasoningOutputTokens"),
    }
    sources = result.get("modelUsage") or {result.get("model"): result.get("usage")}
    rows = []
    for model, counts in sources.items():
        if not isinstance(counts, dict):
            continue
        row = {"model": model_id(model)}
        for key, aliases in fields.items():
            for alias in aliases:
                value = counts.get(alias)
                if type(value) is int and value >= 0:
                    row[key] = value
                    break
        if len(row) > 1:
            rows.append(row)
    return rows


def unpack(agent, stdout, output, receipt):
    if agent == "trae":
        return output.read_text(encoding="utf-8")
    if agent == "claude":
        final = json.loads(stdout)
    else:
        events = [json.loads(line) for line in stdout.splitlines() if line.strip()]
        if agent == "codex":
            turns = [e for e in events if e.get("type") == "turn.completed"]
            if len(turns) != 1 or any(e.get("type") == "turn.failed" for e in events):
                raise ValueError
            receipt["usage"] = usage(turns[0])
            return output.read_text(encoding="utf-8")
        init, final = events[0], events[-1]
        if init.get("type") == "system" and init.get("subtype") == "init":
            receipt["selected_model"] = model_id(init.get("model"))
        if any(e.get("type") in ("tool_call_start", "tool_call_end") for e in events):
            raise ValueError
    if final.get("type") != "result":
        raise ValueError
    data = final.get("data", final)
    receipt["usage"] = usage(data)
    if final.get("subtype") != "success" or data.get("is_error") is not False or data.get("incomplete"):
        raise ValueError
    return data["result"]


def ask(meta, prompt, *, command=()):
    agent, effort = meta["agent"], meta["effort"]
    model = ["--model", meta["model"]] if meta.get("model") else []
    receipt = {**meta, "usage": [], "status": "failed"}
    try:
        with tempfile.TemporaryDirectory(prefix="pmo-ask-") as tmp:
            output = Path(tmp) / "answer.md"
            payload = prompt
            if command:
                cmd = list(command)
            elif agent in ("picode", "claude"):
                cmd = [agent, *model, "--effort", effort, "--max-turns", "1",
                       "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
                if agent == "picode":
                    cmd += ["--safe-mode", "--fallback", "off", "--input-format", "stream-json",
                            "--output-format", "stream-json", "-p"]
                    payload = json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n"
                else:
                    cmd += ["--no-session-persistence", "--output-format", "json", "-p"]
            elif agent in ("trae", "codex"):
                cmd = ["traex" if agent == "trae" else "codex", "exec", "--sandbox", "read-only",
                       "--ephemeral", "--skip-git-repo-check", "-o", str(output)]
                if agent == "codex":
                    cmd += [*model, "--json", "-c", f'model_reasoning_effort="{effort}"']
                cmd += ["-"]
            else:
                raise ValueError("未知问答协议。")
            process = subprocess.run(cmd, input=payload, cwd=tmp, text=True, capture_output=True,
                                     timeout=35 if agent == "trae" else 240)
            value = process.stdout if command else unpack(agent, process.stdout, output, receipt)
            if not process.returncode and isinstance(value, str) and value.strip():
                receipt["status"] = "answered"
                return value.strip(), receipt
    except subprocess.TimeoutExpired:
        receipt["status"] = "timeout"
    except (OSError, ValueError, TypeError, AttributeError, IndexError, KeyError, RecursionError):
        # CLI exceptions, malformed streams and diagnostics can contain private input.
        pass
    return None, receipt


def wait_once(orca):
    """Wait on the current coordinator's inbox, never acknowledge or replay mail."""
    cmd = [orca, "orchestration", "check", "--environment", "local", "--peek", "--wait",
           "--types", "worker_done,escalation,question,decision_gate", "--timeout-ms", "30000", "--json"]
    try:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35)
        if result.returncode:
            return "unknown"
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or data.get("ok") is not True:
            return "unknown"
        fields = data.get("result")
        if not isinstance(fields, dict) or fields.get("cancelled") or fields.get("connectionLost"):
            return "unknown"
        messages = fields.get("messages")
        if isinstance(messages, list):
            if messages:
                return "event"
            if fields.get("timedOut") is True:
                return "pending"
    except (OSError, ValueError, subprocess.TimeoutExpired, RecursionError):
        pass
    return "unknown"
