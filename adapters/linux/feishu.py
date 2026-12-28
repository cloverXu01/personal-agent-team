"""Owner-only text replies via the official long connection client."""
import argparse
from contextlib import closing
from getpass import getpass
import hashlib
import json
import logging
import os
import queue
import re
import sqlite3
import stat
import sys
import threading
import time

import team
from core import routing, operations
from core.activity import Activity
from . import chat, pmo, tracking

CONFIG = pmo.STATE / "feishu.json"


def validate(cfg):
    if (not isinstance(cfg, dict) or set(cfg) != {"app", "secret", "owner"}
            or not re.fullmatch(r"cli_[a-zA-Z0-9]+", cfg["app"])
            or not re.fullmatch(r"ou_[a-zA-Z0-9]+", cfg["owner"])
            or not re.fullmatch(r"\S{12,256}", cfg["secret"])):
        raise ValueError
    return cfg


def setup():
    if not sys.stdin.isatty():
        raise ValueError
    cfg = validate({"app": getpass("全新应用 App ID："),
                    "secret": getpass("全新应用 App Secret："),
                    "owner": getpass("本人在该新应用下的 open_id：")})
    pmo.STATE.mkdir(mode=0o700, exist_ok=True)
    with CONFIG.open("x", encoding="utf-8") as out:
        json.dump(cfg, out)


def config():
    info = CONFIG.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise ValueError
    return validate(json.loads(CONFIG.read_text()))


def parse(data, cfg, now):
    try:
        header, event = data.header, data.event
        sender, msg = event.sender, event.message
        if not (header.event_type == "im.message.receive_v1" and header.app_id == cfg["app"]
                and sender.sender_type == "user" and sender.sender_id.open_id == cfg["owner"]
                and msg.chat_type == "p2p" and msg.message_type == "text"
                and -60 <= now - int(msg.create_time) / 1000 <= 600
                and re.fullmatch(r"om_[a-zA-Z0-9_-]{1,128}", msg.message_id)
                and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", header.event_id)
                and len(msg.content) <= 24576):
            return
        text = json.loads(msg.content)["text"]
        if isinstance(text, str) and text.strip() and len(text.encode()) <= pmo.LIMIT:
            return header.event_id, msg.message_id, text
    except (AttributeError, KeyError, ValueError, TypeError, OverflowError, RecursionError):
        return


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def claim(db, event_id, message_id, now):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS seen (event TEXT PRIMARY KEY, "
                     "message TEXT UNIQUE, received INTEGER)")
        conn.execute("CREATE TABLE IF NOT EXISTS receipt (message TEXT PRIMARY KEY, status TEXT)")
        conn.execute("DELETE FROM seen WHERE received < ?", (now - 86400,))
        conn.execute("DELETE FROM receipt WHERE message NOT IN (SELECT message FROM seen)")
        return conn.execute("INSERT OR IGNORE INTO seen VALUES (?, ?, ?)",
                            (digest(event_id), digest(message_id), now)).rowcount == 1


def receipts(db):
    if not db.exists():
        return {}
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipt'").fetchone():
            return {}
        return dict(conn.execute("SELECT status, count(*) FROM receipt GROUP BY status"))


def record(db, message, status):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO receipt VALUES (?, ?)", (digest(message), status))


def deliver(item, db, reply, conversation=None, tracker=None):
    event, message, text = item
    if not claim(db, event, message, int(time.time())):
        return
    respond(message, text, db, reply, conversation, tracker)


def respond(message, text, db, reply, conversation, tracker):
    status = "failed"
    try:
        if tracker:
            result = tracker.handle(text, conversation)
        else:
            result = conversation.answer(text) if conversation else pmo.ask(text)
        reply(message, result)
        status = "accepted"
    finally:
        if conversation:
            status = conversation.outcome + ":" + status
        record(db, message, status)


def build(cfg, enqueue):
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

    api = (lark.Client.builder().app_id(cfg["app"]).app_secret(cfg["secret"])
           .timeout(8).log_level(lark.LogLevel.ERROR).build())

    def reply(message, text, *, ack=False):
        body = (ReplyMessageRequestBody.builder().msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .uuid(digest("ack:" + message if ack else message)[:32]).build())
        request = ReplyMessageRequest.builder().message_id(message).request_body(body).build()
        if not api.im.v1.message.reply(request).success():
            raise RuntimeError

    def receive(data):
        item = parse(data, cfg, time.time())
        if item:
            enqueue(item)

    handler = (lark.EventDispatcherHandler.builder("", "")
               .register_p2_im_message_receive_v1(receive).build())
    return lark.ws.Client(cfg["app"], cfg["secret"], event_handler=handler,
                          log_level=lark.LogLevel.ERROR), reply


STATUS = re.compile(
    r"(?:请问|看看|查看|查询|查一下|现在|当前|你|还|服务|任务|处理){0,5}"
    r"(?:在线吗?|在吗|是否在线|进度(?:如何|怎样|怎么样|到哪了|呢)?|到哪一步了|做到哪了|还在处理吗|卡住了吗|"
    r"status|progress|are you online)[?？!！。]*", re.I)


class Inbox:
    """One SDK listener. Only the serial worker may touch conversation or ledger."""
    def __init__(self, db, conversation, tracker):
        self.db, self.conversation, self.tracker = db, conversation, tracker
        self.incoming, self.work = queue.Queue(24), queue.Queue(8)
        self.activity = Activity(lambda key: team.ROLES[key]["names"][0] if key else "自动选角")
        conversation.activity = self.activity

    def submit(self, item):
        self.incoming.put_nowait(item)

    def start(self, reply):
        self.reply = reply
        for source, handle in ((self.incoming, self.accept), (self.work, self.process)):
            threading.Thread(target=self.consume, args=(source, handle), daemon=True).start()

    def close(self):
        for source in (self.incoming, self.work):
            source.put(None)
            source.join()

    def consume(self, source, handle):
        while True:
            try:
                item = source.get(timeout=5)
            except queue.Empty:
                if source is self.work:
                    self.conversation.expire(time.monotonic())
                continue
            try:
                if item is None:
                    return
                handle(*item)
            except Exception:
                # Never log or replay a body on ambiguous delivery.
                (self.db.parent / "delivery-failed").touch()
            finally:
                del item
                source.task_done()

    def local(self, message, answer):
        status = "local:failed"
        try:
            self.reply(message, answer)
            status = "local:accepted"
        finally:
            record(self.db, message, status)

    def accept(self, event, message, text):
        if not claim(self.db, event, message, int(time.time())):
            return
        text = text.strip()
        if STATUS.fullmatch(text):
            waiting = self.work.qsize()
            self.local(message, self.activity.describe() + (f" 另有 {waiting} 条排队。" if waiting else ""))
            return
        if self.work.full():
            self.local(message, "队列已满，本条未执行，请稍后重试。")
            return
        try:
            long_job = (text.startswith("跟踪任务") or bool(operations.START.match(text))
                        or bool(routing.plan(text, team.NAMES)[1]))
        except ValueError:
            long_job = False
        if long_job:
            self.ack(message, "已收到，排队处理。发「进度」可查当前活动。")
        self.work.put_nowait((message, text, long_job))

    def ack(self, message, text):
        try:
            self.reply(message, text, ack=True)
        except Exception:
            # A missing acknowledgement neither cancels nor repeats the task.
            pass

    def process(self, message, text, acknowledged):
        # At most one automatic acknowledgement. Serialize it with the final
        # reply, so a timer cannot send a stale notification after completion.
        lock = threading.Lock()
        done = False
        before = self.activity.changed

        def delayed():
            nonlocal acknowledged
            with lock:
                if not done and not acknowledged and self.activity.changed != before:
                    acknowledged = True
                    self.ack(message, self.activity.describe())

        def final(mid, result):
            nonlocal done
            with lock:
                done = True
                if self.activity.changed != before and (acknowledged or len(self.activity.steps) > 1):
                    result += "\n" + self.activity.describe(brief=True)
                self.reply(mid, result)

        timer = threading.Timer(4, delayed)
        timer.daemon = True
        if not acknowledged:
            timer.start()
        try:
            respond(message, text, self.db, final, self.conversation, self.tracker)
        finally:
            timer.cancel()
            with lock:
                done = True


def listen():
    tracker = tracking.Tracker()
    inbox = Inbox(pmo.STATE / "seen.sqlite", chat.Conversation(), tracker)
    client, reply = build(config(), inbox.submit)
    tracker.start()
    inbox.start(reply)
    client.start()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "listen", "receipts"))
    try:
        action = parser.parse_args().action
        if action == "receipts":
            print(json.dumps(receipts(pmo.STATE / "seen.sqlite")))
        else:
            (setup if action == "setup" else listen)()
    except Exception:
        sys.exit("请检查新应用配置、文件权限、依赖或连接状态。")
