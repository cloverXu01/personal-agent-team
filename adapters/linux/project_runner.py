"""Fixed operations inside a fresh mount, process, user and network namespace."""
import ctypes
import errno
import importlib.util
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import unittest


def restrict():
    # No exec, process/thread creation, sockets, namespace changes or mounts.
    sec = ctypes.CDLL("libseccomp.so.2")
    ptr = ctypes.c_void_p
    sec.seccomp_init.restype = ptr
    ctx = ptr(sec.seccomp_init(0x00050000 | errno.EPERM))
    if not ctx:
        raise RuntimeError
    for name in ("read write close openat newfstatat fstat stat lstat access getcwd lseek "
                 "getdents64 readlink readlinkat statx ioctl fcntl dup dup2 poll select pselect6 nanosleep "
                 "clock_gettime clock_nanosleep gettimeofday getrandom getpid gettid getuid "
                 "geteuid getgid getegid mmap mprotect munmap mremap brk madvise futex "
                 "rt_sigreturn rt_sigprocmask rt_sigaction sigaltstack exit exit_group").split():
        number = sec.seccomp_syscall_resolve_name(name.encode())
        if number >= 0 and sec.seccomp_rule_add(ctx, 0x7fff0000, number, 0):
            raise RuntimeError
    if sec.seccomp_load(ctx):
        raise RuntimeError


def git(*args):
    return subprocess.check_output(["/usr/bin/git", "--no-pager", "-c", "core.hooksPath=/dev/null",
                                    "-c", "core.fsmonitor=false", *args], text=True)


def compare(action):
    # Construct the index from plain files. Never trust a project's .git or config.
    os.chdir("/scratch")
    git("init", "-q", "--template=")
    shutil.copytree("/base", ".", dirs_exist_ok=True)
    git("add", "-A")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "baseline", "--allow-empty", "--no-gpg-sign")
    for path in Path("/base").iterdir():
        if path.is_dir():
            shutil.rmtree(path.name)
        else:
            Path(path.name).unlink()
    shutil.copytree("/work", ".", dirs_exist_ok=True)
    if action == "status":
        return git("status", "--short", "--untracked-files=all")
    git("add", "-N", ".")
    return git("diff", "--no-ext-diff", "--no-textconv", "--no-color",
               "--numstat" if action == "stat" else "--patch")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    action = sys.argv[1]
    if action in ("status", "diff", "stat"):
        print(compare(action), end="")
    elif action in ("build", "test"):
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        restrict()
        root = Path("/work")
        for path in root.rglob("*.json"):
            json.loads(path.read_text())
        sources = list(root.rglob("*.py"))
        if not sources and (action == "test" or not any(root.rglob("*.json"))):
            sys.exit(2)
        for path in sources:
            compile(path.read_text(), path.name, "exec")
        if action == "test":
            sys.path[:0] = ["/work", "/work/src"]
            suite = unittest.TestSuite()
            for path in sorted(root.rglob("test*.py")):
                # Include tests/ trees without package markers. Keep package
                # names for relative imports and avoid same-basename collisions.
                name = ".".join(path.relative_to(root).with_suffix("").parts)
                spec = importlib.util.spec_from_file_location(name, path)
                module = importlib.util.module_from_spec(spec)
                sys.modules[name] = module
                spec.loader.exec_module(module)
                suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
            result = unittest.TextTestRunner(stream=sys.stderr).run(suite)
            if not result.wasSuccessful() or result.testsRun <= len(result.skipped):
                sys.exit(3)
        # Only a completion marker is accepted. Test output goes to /dev/null.
        sys.exit(42)
    else:
        sys.exit(4)
