"""Opt-in synthetic proof: external PMO + protected PiCode + disposable Orca ledger.

Run with -I -B on the Linux host. No paired clients, incoming messages or user input.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time


SHARE = Path.home() / ".local/share"
ORCA = SHARE / "personal-team-orca"
APP = SHARE / "personal-agent-team/app"


def require(condition):
    if not condition:
        raise ValueError


@contextmanager
def ledger(profile):
    # Separate mount, network and PID namespaces. The only writable shared directory
    # is the disposable profile. Do not expose the PMO, existing Orca profile or home.
    command = [
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
        "--hostname", "orca-fixture", "--clearenv", "--setenv", "HOME", "/profile",
        "--setenv", "USER", "runner", "--setenv", "SHELL", "/bin/sh",
        "--setenv", "PATH", "/opt/orca/bin:/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
        "--setenv", "ORCA_USER_DATA_PATH", "/profile/data",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", ORCA / "passwd", "/etc/passwd", "--ro-bind", ORCA / "hosts", "/etc/hosts",
        "--ro-bind", ORCA / "current", "/opt/orca", "--bind", profile, "/profile",
        "--chdir", "/profile", "--", "/opt/orca/bin/orca-ide",
    ]

    def call(*args, expect_error=None):
        flags = [] if args[0] == "plugin" else ["--environment", "local"]
        proc = subprocess.run([*command, *args, *flags, "--json"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=15)
        data = json.loads(proc.stdout or proc.stderr)
        if expect_error:
            require(proc.returncode != 0 and data["error"]["code"] == expect_error)
            return data["error"]
        require(proc.returncode == 0 and data["ok"])
        return data["result"]

    with subprocess.Popen([*command, "serve", "--bind", "127.0.0.1", "--port", "17668",
                           "--refuse-public", "--no-pairing"], stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            for _ in range(30):
                require(server.poll() is None)
                try:
                    status = call("status")
                except ValueError:
                    time.sleep(0.25)
                    continue
                if status["runtime"]["reachable"] and status["graph"]["state"] == "ready":
                    break
                time.sleep(0.25)
            else:
                raise TimeoutError
            require(status["runtime"]["appVersion"] == "1.4.324")
            require(not call("agent", "installed")["agents"] and not call("bot", "list")["bots"])
            yield call
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


def check_extension(profile, call):
    # Offline schema validation only. No plugin is installed or executed.
    call("plugin", "create", "/profile/fixture", "--template", "theme")
    call("plugin", "validate", "/profile/fixture")
    path = profile / "fixture/orca-plugin.json"
    manifest = json.loads(path.read_text())
    manifest["contributes"]["agentHarnesses"] = [{"id": "picode"}]
    path.write_text(json.dumps(manifest))
    error = call("plugin", "validate", "/profile/fixture", expect_error="plugin_invalid")
    require("agentHarnesses" in str(error) and "must be empty" in str(error))
    call("agent", "models", "--agent", "picode", expect_error="invalid_argument")
    print("PASS: reserved plugin field; PiCode is not a native agent here.")


def protected_answer(count, minutes):
    # Only the external PMO process sees its existing approved configuration.
    sys.path.insert(0, str(APP))
    import team
    from adapters.linux import chat, dialogue

    meta, question = team.route(
        f"@助理 模拟排期：{count}项活动，每项{minutes}分钟，不设间隔。"
        "共多少分钟？只回答阿拉伯数字，不带单位。")
    owner = chat.Conversation()
    model = owner.configured_model()
    gateway = chat.approved_gateway(owner.state, model)
    require(gateway and meta["agent"] == "picode" and chat.safe_work_question(question))
    raw = chat.generate(model, meta["role"], question, {}, gateway)
    answer, _ = dialogue.unpack(raw, {}, meta["role"])
    return answer


def exercise(call):
    call("repo", "add", "--kind", "folder", "--path", "/profile/workspace")
    # Orca needs a live local coordinator handle. This terminal only waits;
    # it is never an agent, receives no prompts and cannot consume model output.
    handle = call("terminal", "create", "--worktree", "path:/profile/workspace",
                  "--command", "exec /usr/bin/sleep 180")["terminal"]["handle"]

    def op(action, *args):
        return call("orchestration", action, "--from", handle, *args)

    expected = {}
    try:
        run = op("run-create", "--objective", "External PMO verification; no native worker")["runId"]
        for fixture in (True, False):
            count = 3 + secrets.randbelow(7)
            minutes = 11 + secrets.randbelow(19)
            label = "rejection fixture" if fixture else "protected PiCode"
            spec = f"Synthetic {label}: {count} x {minutes} minutes"
            task = op("task-create", "--run", run, "--spec", spec)
            require(task["status"] == "ready")
            total = count * minutes
            answer = str(total + 1) if fixture else protected_answer(count, minutes)
            verified = answer == str(total)
            # Never write raw model output to the ledger, even on failure.
            state = "completed" if verified else "failed"
            result = "verified minutes=" + str(total) if verified else "answer mismatch"
            receipt = f"external PMO; {label}; native worker=no; {result}"
            updated = op("task-update", "--run", run, "--id", task["taskId"],
                         "--status", state, "--result", receipt)
            require(updated["taskId"] == task["taskId"] and updated["status"] == state)
            expected[task["taskId"]] = (spec, state, receipt)
            require(verified != fixture)
    finally:
        call("terminal", "close", "--terminal", handle, "--tab")

    # A fresh CLI call after closing the coordinator must see both exact records.
    tasks = call("orchestration", "task-list", "--run", run, "--full")["tasks"]
    require(len(tasks) == len(expected) == 2 and all(t["run_id"] == run for t in tasks))
    require({t["id"]: (t["spec"], t["status"], t["result"]) for t in tasks} == expected)
    require(not call("terminal", "list")["terminals"])
    print("PASS: protected PiCode answer verified; deliberately wrong fixture rejected.")
    print("PASS: external coordinator closed; both Orca task receipts read back exactly.")


def main():
    os.umask(0o077)
    require(sys.argv[1:] == ["--synthetic"] and sys.flags.isolated and sys.dont_write_bytecode)
    with tempfile.TemporaryDirectory(dir=ORCA / "stage") as temp:
        profile = Path(temp)
        (profile / "workspace").mkdir()
        with ledger(profile) as call:
            check_extension(profile, call)
            exercise(call)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("FAIL: check the isolated server, CLI contract and protected model approval.")
