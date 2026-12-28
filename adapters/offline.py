"""Deterministic executor example. Only small unsigned products, no evaluation or I/O."""
import re

from core.collaboration import Result


class Arithmetic:
    def execute(self, task, timeout):
        if timeout <= 0:
            raise TimeoutError
        match = re.fullmatch(r"(\d{1,5})\s*[*×]\s*(\d{1,5})", task.request)
        if not match:
            raise ValueError
        total = str(int(match[1]) * int(match[2]))
        if task.stage == "review":
            return Result(total, verdict="pass" if total == task.draft else "revise")
        return Result(total)
