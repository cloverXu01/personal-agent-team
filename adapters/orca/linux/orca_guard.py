"""Track only this systemd unit's own orcad lock on a dedicated local profile."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import time

BASE = Path(__file__).resolve().parent
PROFILE = BASE / "profile"
LOCK = PROFILE / "data/orcad.lock"
MARK = BASE / "observed.sha256"
LEASE = PROFILE / ".server-lease"


def fingerprint():
    if LOCK.is_symlink() or LOCK.resolve() != LOCK or LOCK.stat().st_size > 16384:
        raise ValueError
    raw = LOCK.read_bytes()
    info = json.loads(raw)
    if (info.get("role") != "orcad" or info.get("host") != "orca-local"
            or info.get("identity") != str(os.getuid())):
        raise ValueError
    return hashlib.sha256(raw).hexdigest(), info


def before():
    # bwrap holds a shared record lock for the whole sandbox lifetime.
    with LEASE.open("a+") as lease:
        fcntl.lockf(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(LOCK):
            digest, _ = fingerprint()
            if digest != MARK.read_text():
                raise ValueError
            # Preserve the prior record outside the sandbox; never clear an unknown lock.
            LOCK.replace(BASE / "previous-orcad.lock")
        MARK.unlink(missing_ok=True)


def observe():
    # cgroup v2: bind proof to a live process inside this service, not just a hostname.
    group = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                 if line.startswith("0::/"))
    if not group.endswith("/personal-team-orca.service"):
        raise ValueError
    members = Path("/sys/fs/cgroup") / group.lstrip("/") / "cgroup.procs"
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    for _ in range(100):
        if LOCK.exists():
            digest, info = fingerprint()
            for pid in members.read_text().split():
                proc = Path("/proc") / pid
                try:
                    ns = os.readlink(proc / "ns/pid").split(":")[-1]
                    fields = (proc / "status").read_text().splitlines()
                    inner = next(s.split()[-1] for s in fields if s.startswith("NSpid:"))
                    if (info.get("linuxPidNs") == ns and str(info["pid"]) == inner
                            and info.get("bootId") == boot and (proc / "root/profile").samefile(PROFILE)
                            and any((proc / "exe").samefile(node)
                                    for node in (BASE / "current/runtimes").glob("*/bin/node"))):
                        with MARK.open("x") as out:
                            out.write(digest)
                        return
                except FileNotFoundError:
                    continue
        time.sleep(0.1)
    raise ValueError


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["before"]:
        before()
    elif sys.argv[1:] == ["observe"]:
        observe()
    else:
        sys.exit(64)
