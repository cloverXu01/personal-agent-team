"""Offline, single-owner PMO. Run from the release root with python -m."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import socket
import socketserver
import sys
import tempfile

import team

STATE = team.ROOT / ".local"
SOCKET = STATE / "pmo.sock"
LIMIT = 4096
SECTIONS = {
    "工作简报": ("tasks", ("日期", "事项", "负责人", "截止", "状态", "下一步", "来源")),
    "知识": ("knowledge", ("标题", "结论", "依据", "边界", "日期")),
    "记忆": ("memory", ("范围", "偏好", "依据", "复查")),
}


def validate(section, rows):
    fields = SECTIONS[section][1]
    if not isinstance(rows, list) or len(rows) > 50:
        raise ValueError
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(fields):
            raise ValueError
        for value in row.values():
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError
    return rows


def write_json(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(value, out, ensure_ascii=False)
            out.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def snapshot(state, section):
    return state / SECTIONS[section][0] / "approved.json"


def read_section(state, section, term):
    path = snapshot(state, section)
    if not path.exists():
        return section + "：尚未导入经确认的摘要。"
    rows = validate(section, json.loads(path.read_text(encoding="utf-8")))
    items = ["；".join(f"{k}：{r[k]}" for k in SECTIONS[section][1])
             for r in rows if any(term.casefold() in v.casefold() for v in r.values())]
    body = "\n".join(items) or "没有匹配项。"
    if len(body) > 3000:
        return section + "：结果过长，请在栏目名后加空格和关键词。"
    return section + "（本地快照）\n" + body


def respond(text, state=STATE):
    text = text.strip()
    if not text or len(text.encode()) > LIMIT:
        raise ValueError
    selection = state / "memory" / "selection.json"
    if text == "切回自动":
        selection.unlink(missing_ok=True)
        return "已切回自动路由。"
    saved = json.loads(selection.read_text()) if selection.exists() else {}
    if text == "菜单":
        names = "、".join("@" + r["names"][0] for r in team.ROLES.values())
        return (names + "\n选择：" + (saved.get("role") or "自动") + " / "
                + (saved.get("engine") or "自动")
                + "\n工作简报、知识、记忆（可加空格和关键词）、切回自动。"
                + "\n离线模式：只查本地摘要或预览角色与工具，不执行项目或发送资料给模型。")
    if text.startswith(("@", "＠")):
        saved, text = team.mentions(text)
        if not text:
            team.route("预览", **saved)
            write_json(selection, saved)
            return "已选择：" + " / ".join(saved.values())
        meta, body = team.route(text, **saved)
        write_json(selection, saved)
    else:
        meta, body = team.route(text, **saved)
    key, _, term = body.partition(" ")
    if key in SECTIONS:
        return read_section(state, key, term.strip())
    role = team.ROLES[meta["role"]]
    return (f"路由预览：{role['names'][0]} / {meta['agent']}。"
            + role["instruction"] + "\n离线模式，未调用模型、未执行任务。发送“菜单”查看本地功能。")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(3)
        try:
            raw = self.rfile.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError
            reply = respond(raw.decode())
        except (ValueError, OSError, KeyError, TypeError):
            reply = "无法处理，请检查点名、长度、工具约束或本地摘要。"
        self.wfile.write(reply.encode())


def serve():
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        SOCKET.unlink(missing_ok=True)
        with socketserver.UnixStreamServer(str(SOCKET), Handler) as server:
            server.serve_forever()


def ask(text):
    if len(text.encode()) > LIMIT:
        raise ValueError
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(SOCKET))
        client.sendall(text.encode())
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as stream:
            result = stream.read(16385)
        if not result or len(result) > 16384:
            raise ValueError
        return result.decode()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("serve", "ask", "load"))
    parser.add_argument("section", nargs="?", choices=list(SECTIONS))
    args = parser.parse_args()
    if args.action == "serve":
        serve()
    elif args.action == "ask":
        print(ask(sys.stdin.read(LIMIT + 1)))
    elif args.section:
        data = sys.stdin.buffer.read(512001)
        if len(data) > 512000:
            raise ValueError
        write_json(snapshot(STATE, args.section), validate(args.section, json.loads(data)))
        print("已替换本地摘要。")
    else:
        parser.error("缺少栏目名。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError):
        sys.exit("服务不可用或输入有误。")
