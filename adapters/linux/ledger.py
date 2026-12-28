"""Local-only Orca 1.4.324 ledger. Only generated IDs and enum states cross this boundary."""
import json
from pathlib import Path
import re
import subprocess
import uuid

ORCA = Path.home() / ".local/share/personal-team-orca"
LABEL = "PMO-Ledger-v1"
WORKSPACE = "/profile/team"
NUMBER = re.compile(r"T[0-9a-f]{32}")
FINAL = ("completed", "failed")


def require(ok):
    if not ok:
        raise ValueError


def _cli(*args):
    # Match isolated-orca.sh: no network, login environment, paired host or PMO mount.
    cmd = [
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
        "--hostname", "orca-local", "--clearenv", "--setenv", "HOME", "/profile",
        "--setenv", "USER", "runner", "--setenv", "SHELL", "/bin/sh",
        "--setenv", "PATH", "/opt/orca/bin:/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
        "--setenv", "ORCA_USER_DATA_PATH", "/profile/data",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", ORCA / "passwd", "/etc/passwd", "--ro-bind", ORCA / "hosts", "/etc/hosts",
        "--ro-bind", ORCA / "current", "/opt/orca", "--bind", ORCA / "profile", "/profile",
        "--chdir", "/profile", "--", "/opt/orca/bin/orca-ide", *args, "--environment", "local", "--json",
    ]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=3, env={})
    require(proc.returncode == 0)
    response = json.loads(proc.stdout)
    require(response["ok"] is True)
    return response["result"]


class Ledger:
    def _runs(self):
        result = _cli("orchestration", "run-list", "--full")
        require(not result.get("nextCursor"))
        return [r for r in result["runs"] if r["objective"] == LABEL]

    def _coordinator(self, run):
        result = _cli("terminal", "list", "--limit", "200")
        require(not result["truncated"])
        live = [t for t in result["terminals"] if t["connected"]]
        # This profile is dedicated. Never displace or adopt an unrelated terminal.
        if live:
            terminal, = live
            require(terminal["title"] == LABEL and terminal["worktreePath"] == WORKSPACE
                    and terminal["writable"] and not terminal["orphaned"]
                    and run and terminal["handle"] == run["coordinator_handle"])
            return terminal["handle"]
        handle = _cli("terminal", "create", "--worktree", "path:" + WORKSPACE,
                      "--title", LABEL, "--command", "exec /usr/bin/sleep infinity")["terminal"]["handle"]
        if run:
            resumed = _cli("orchestration", "run-use", "--id", run["id"], "--from", handle)
            require(resumed["runId"] == run["id"])
        return handle

    def initialize(self):
        runs = self._runs()
        if not runs:
            handle = self._coordinator(None)
            _cli("orchestration", "run-create", "--objective", LABEL, "--from", handle)
            runs = self._runs()
        run, = runs
        self._coordinator(run)

    def _find(self, run, number):
        data = _cli("orchestration", "task-list", "--run", run, "--full")
        require(data["runId"] == run and data["count"] == len(data["tasks"]))
        rows = [t for t in data["tasks"] if t["spec"] == number]
        if not rows:
            return None
        row, = rows
        require(row["run_id"] == run and row["task_title"] == row["display_name"] == number
                and row["result"] is None and json.loads(row["deps"]) == [] and not row["parent_id"])
        return row

    def sync(self, number, target, *, readonly=False):
        require(NUMBER.fullmatch(number) and target in FINAL)
        run, = self._runs()
        rid = run["id"]
        row = self._find(rid, number)
        if not readonly and (not row or row["status"] == "ready"):
            handle = self._coordinator(run)
            scope = ("--run", rid, "--from", handle)
            if not row:
                # Stable UUID for the same logical creation, including a lost acknowledgement.
                created = _cli("orchestration", "task-create", *scope, "--spec", number,
                               "--retry-request", str(uuid.UUID(hex=number[1:])))
                row = self._find(rid, number)
                require(row and row["id"] == created["taskId"])
            if row["status"] == "ready":
                task_id = row["id"]
                _cli("orchestration", "task-update", *scope, "--id", task_id, "--status", target)
                row = self._find(rid, number)
                require(row and row["id"] == task_id)
        require(row and row["status"] == target)
        return target
