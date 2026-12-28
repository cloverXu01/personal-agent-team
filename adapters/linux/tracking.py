"""Optional owner-only receipts for explicitly tracked, protected text generation."""
from contextlib import closing, contextmanager
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import uuid

from . import chat, pmo
from .ledger import FINAL, NUMBER, Ledger, require

HELP = "发「跟踪任务：具体要求」跟踪独立文字任务；发「任务状态 编号」核对。只记录编号、时间、状态。"
PENDING = "账本待核对，暂不能确认状态。"
RESULT = {"completed": "文字生成已完成，不代表已发送、执行或审核。",
          "failed": "文字生成失败或中断，未自动重试。"}


class Tracker:
    def __init__(self, path=pmo.STATE / "tracking.sqlite", ledger=None):
        self.path = path
        self.ledger = ledger or Ledger()
        self.lock = threading.Lock()

    @contextmanager
    def db(self):
        st = self.path.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=.5)) as conn, conn:
            yield conn

    def initialize(self):
        require(not self.path.exists())
        self.ledger.initialize()
        self.path.touch(mode=0o600, exist_ok=False)
        with self.db() as db:
            db.execute("CREATE TABLE tasks (number TEXT PRIMARY KEY, updated INTEGER NOT NULL, "
                       "state TEXT NOT NULL)")

    def begin(self):
        number = "T" + uuid.uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO tasks VALUES (?, ?, 'running')", (number, int(time.time())))
        return number

    def _set(self, number, status):
        with self.db() as db:
            require(db.execute("UPDATE tasks SET state=?, updated=? WHERE number=?",
                               (status, int(time.time()), number)).rowcount == 1)

    def check(self, number):
        if not self.lock.acquire(blocking=False):
            return PENDING
        try:
            with self.db() as db:
                row = db.execute("SELECT state FROM tasks WHERE number=?", (number,)).fetchone()
            if not row:
                return "未找到这个任务编号。"
            state, = row
            if state == "running":
                return "处理中，尚无完成回执。"
            target = state.removeprefix("pending_")
            require(target in FINAL)
            if state in FINAL:
                require(self.ledger.sync(number, target, readonly=True) == target)
            else:
                require(self.ledger.sync(number, target) == target)
                self._set(number, target)
            return RESULT[target]
        except Exception:
            # Never expose SDK, subprocess, SQLite or model diagnostics to chat or logs.
            return PENDING
        finally:
            self.lock.release()

    def interrupt_stale(self):
        # Only at process start, before admitting any messages. Never replay input.
        with self.db() as db:
            db.execute("UPDATE tasks SET state='pending_failed' WHERE state='running'")

    def reconcile(self):
        with self.db() as db:
            rows = db.execute("SELECT number FROM tasks WHERE state IN "
                              "('pending_completed','pending_failed') ORDER BY updated LIMIT 16").fetchall()
        for number, in rows:
            if self.check(number) == PENDING:
                # Rotate a conflicting row so it cannot starve later receipts.
                with self.db() as db:
                    db.execute("UPDATE tasks SET updated=? WHERE number=?", (int(time.time()), number))
                break

    def start(self):
        try:
            if not self.path.exists():
                return
            self.interrupt_stale()
        except Exception:
            pass

        def retry():
            while True:
                try:
                    self.reconcile()
                except Exception:
                    pass
                time.sleep(30)

        threading.Thread(target=retry, daemon=True).start()

    def handle(self, text, conversation):
        command = text.strip()
        if not command.startswith(("跟踪任务", "任务状态")):
            answer = conversation.answer(text)
            if command in ("菜单", "帮助") and conversation.gateway:
                return answer + "\n" + HELP
            return answer
        conversation.outcome = "local"
        query = re.fullmatch(rf"任务状态[\s:：]+({NUMBER.pattern})", command)
        if query:
            return query[1] + "：" + self.check(query[1])
        task = re.fullmatch(r"跟踪任务\s*[:：]\s*(.+)", command, re.S)
        if not task or not task[1].strip() or task[1].startswith(("跟踪任务", "任务状态")):
            return HELP
        # A fresh task cannot inherit chat content or overwrite the ordinary conversation.
        isolated = chat.Conversation(conversation.state, conversation.engine,
                                     memory_state=conversation.memory_state)
        conversation.expire(time.monotonic())
        isolated.role = conversation.role
        isolated.routes = conversation.routes.copy()
        isolated.selection_until = conversation.selection_until
        isolated.activity = conversation.activity
        number = None

        def begin():
            nonlocal number
            number = self.begin()

        try:
            answer = isolated.answer(task[1], before_generate=begin)
        except Exception:
            if not number:
                return "无法登记，未调用模型。普通问答仍可使用。"
            answer = "生成中断，未自动重试。"
            isolated.outcome = "unavailable"
        conversation.outcome = isolated.outcome
        if not number:
            return answer + "\n未创建跟踪任务。"
        target = "completed" if isolated.outcome == "generated" else "failed"
        try:
            self._set(number, "pending_" + target)
            receipt = self.check(number)
        except Exception:
            receipt = PENDING
        return f"{answer}\n\n{number}：{receipt}\n查询：任务状态 {number}"


if __name__ == "__main__":
    os.umask(0o077)
    try:
        require(sys.argv[1:] == ["--init"])
        Tracker().initialize()
    except Exception:
        sys.exit("未初始化：请检查专用工作区、常驻服务、协调身份和账本是否已存在。")
