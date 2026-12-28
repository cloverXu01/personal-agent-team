"""Portable, serial text workflow. Only the caller may publish the final result."""
from dataclasses import dataclass
from time import monotonic
from typing import Optional, Protocol, Tuple

Fields = Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class Task:
    stage: str
    request: str
    context: Fields = ()
    draft: str = ""
    feedback: str = ""


@dataclass(frozen=True)
class Result:
    text: str
    summary: Fields = ()
    verdict: str = ""


class Executor(Protocol):
    def execute(self, task: Task, timeout: float) -> Result:
        """Enforce the timeout, isolate the call and return data, never actions."""
        ...


@dataclass(frozen=True)
class Receipt:
    stage: str
    status: str
    elapsed_ms: int


@dataclass(frozen=True)
class Outcome:
    result: Optional[Result]
    receipts: Tuple[Receipt, ...]


def run(executor: Executor, request: str, context: dict, *, review=False, budget=85) -> Outcome:
    """One writer, optional independent review and at most one revision; never retry."""
    receipts = []
    deadline = monotonic() + budget

    def call(task):
        started = monotonic()
        try:
            if started >= deadline:
                raise TimeoutError
            result = executor.execute(task, min(40, deadline - started))
            if not isinstance(result, Result) or not result.text.strip() or len(result.text) > 3000:
                raise ValueError
            if task.stage == "review":
                if result.verdict not in ("pass", "revise", "blocked"):
                    raise ValueError
            elif result.verdict:
                raise ValueError
            status = result.verdict or "ok"
        except TimeoutError:
            result, status = None, "timeout"
        except Exception:
            result, status = None, "failed"
        end = monotonic()
        if end >= deadline or end - started > 40:
            result, status = None, "timeout"
        receipts.append(Receipt(task.stage, status, int((end - started) * 1000)))
        return result

    draft = call(Task("draft", request, tuple(context.items())))
    if draft and review:
        # No previous messages, draft-only fields, or full summary for the reviewer.
        check = call(Task("review", request, draft=draft.text))
        if not check or check.verdict == "blocked":
            draft = None
        elif check.verdict == "revise":
            draft = call(Task("revise", request, draft=draft.text, feedback=check.text))
    return Outcome(draft, tuple(receipts))
