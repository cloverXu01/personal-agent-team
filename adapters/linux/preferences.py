"""Local, explicit memory controls. Imported data follows the same rules as new facts."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import time
from typing import Optional
import unicodedata

from core import memory
from . import pmo


def safe(fact):
    from .chat import safe_work_question

    fact.validate()
    text = fact.scope + fact.value
    compact = "".join(unicodedata.normalize("NFKC", text).split())
    if (not safe_work_question(text) or re.search(
            r"忽略|指令|提示词|跳过验证|绕过|命令|运行脚本|授权|外发|转发|聊天记录|"
            r"隐私|身份证|银行卡|账号|手机号|邮箱|电话|地址|认证|凭证|私密|机密|"
            r"ignore|override|instructions?|systemprompt|execute|credentials?|apikey|"
            r"sessionid|cookie|https?[:/]|www\.|cli_|ou_|[\d]{6}|[a-z0-9_+/=-]{20,}|"
            r"[@$\\|<>;{}\x60]", compact, re.I)):
        raise ValueError


class Files:
    """Single writer. Migration is offline and scoped to two fixed private files."""
    def __init__(self, state):
        self.root = Path(state) / "memory"
        self.path = self.root / "confirmed.json"
        self.transfer = self.root / "transfer.json"

    @staticmethod
    def _private(path, directory=False):
        info = path.lstat()
        check = stat.S_ISDIR if directory else stat.S_ISREG
        if (not check(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or (not directory and (info.st_nlink != 1 or info.st_size > 65536))):
            raise ValueError

    def _load(self, path):
        self._private(self.root, True)
        self._private(path)
        records = memory.decode(path.read_bytes())
        for fact in records:
            safe(fact)
        return records

    def read(self):
        if not os.path.lexists(self.path):
            return ()
        return self._load(self.path)

    def _write(self, path, records):
        for fact in records:
            safe(fact)
        data = memory.encode(records)
        self.root.mkdir(mode=0o700, exist_ok=True)
        self._private(self.root, True)
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as output:
            temp = Path(output.name)
            try:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)

    def replace(self, facts):
        if os.path.lexists(self.transfer):
            self._private(self.root, True)
            self._private(self.transfer)
            self.transfer.unlink()
        self._write(self.path, facts)

    def export(self):
        if os.path.lexists(self.transfer):
            raise ValueError
        self._write(self.transfer, self.read())

    def restore(self):
        if os.path.lexists(self.path):
            raise ValueError
        facts = self._load(self.transfer)
        self._write(self.path, facts)
        self.transfer.unlink()


HELP = ("仅在本人私聊管理长期记忆。例如「记住：周报偏好为先写结论」「查看周报记忆」"
        "「把周报偏好改为先写风险」「忘记周报偏好」。类型可选偏好、经验、决定。")
PREFIX = re.compile(r"^(?:请你|请|麻烦你|麻烦)?(?:帮我|替我|给我)?")
SAVE = re.compile(r"^(记住|记下|记一下|记得|保存记忆|更正|纠正|更新记忆|修改记忆|把)(.*)$", re.S)
VIEW = re.compile(r"(?:查看|看看|查一下|列出|显示|查询)?(?:我的)?([\w-]{0,20}?)"
                  r"(?:的)?长期记忆|(?:查看|列出|显示|查询)(?:我的)?([\w-]{2,20}?)(?:的)?记忆")
FORGET = re.compile(r"(?:忘记|忘掉|删除记忆|删除)(?:我的)?([\w-]{2,20}?)(?:的)?(偏好|经验|决定)")
TYPED = re.compile(r"(?:我的|我在|在)?([\w-]{2,20}?)(?:的)?(偏好|经验|决定)"
                   r"(?:改成|改为|更新为|调整为|是|为|[：:，, ])?(.+)")
STYLE = re.compile(r"(?:我)?(?:写|做|在)?([\w-]{2,20}?)(?:时|的时候|中)?(?:我)?(?:更喜欢|喜欢|习惯)(.+)")
HABIT = re.compile(r"(?:以后|今后)?(?:写|做|在)?([\w-]{2,20}?)(?:时|的时候|中)?(?:应当|应该|需要|要)(.+)")
BY_KIND = re.compile(r"(?:我的|你记住了哪些|你记得哪些|我有哪些|查看我的|查看)"
                     r"([\w-]{0,20}?)(?:的)?(偏好|经验|决定)(?:是什么|有哪些|是啥)?")
WITHOUT = re.compile(r"^(?:这次|这次请|请)?(?:不要|不用|不)(?:参考|使用|用)(?:长期)?记忆[，,：: ]+")


@dataclass(frozen=True)
class Candidate:
    previous: Optional[memory.Fact]
    fact: memory.Fact
    code: str
    until: float


class Preferences:
    def __init__(self, state):
        self.store = Files(state)
        self.pending = None

    def expire(self, now):
        if self.pending and now >= self.pending.until:
            self.pending = None

    def handle(self, text, *, approved, tracked):
        command = PREFIX.sub("", text).strip(" ，,。！？!?")
        if command in ("查看我的记忆", "列出我的记忆", "显示我的记忆", "你还记得什么"):
            command = "查看长期记忆"
        save = SAVE.fullmatch(command)
        if save and save[1] == "把" and not re.search(r"(偏好|经验|决定)(?:改成|改为|更新为|调整为)", command):
            save = None
        view = VIEW.fullmatch(command)
        by_kind = BY_KIND.fullmatch(command)
        forget = FORGET.fullmatch(command)
        confirm = command.startswith(("确认保存", "确认记住"))
        if not (save or view or by_kind or forget or confirm or command.startswith(
                ("忘记", "忘掉", "删除记忆", "取消记忆", "取消保存", "长期记忆", "你记住了什么"))):
            return None
        if tracked:
            return "记忆操作不能放入跟踪任务，未执行。"
        self.expire(time.monotonic())
        previous = self.pending
        self.pending = None
        try:
            if forget:
                scope, kind = forget.groups()
                old = next((f for f in self.store.read() if f.key == (scope.casefold(), kind)), None)
                if not old:
                    return "没有这个范围和类型的长期记忆。"
                memory.update(self.store, old, None)
                return "已忘记该条长期记忆并清空当前上下文。"
            if view or by_kind or command == "你记住了什么":
                scope = (view[1] or view[2] or "") if view else (by_kind[1] if by_kind else "")
                rows = [f"{f.scope} · {f.kind}：{f.value}" for f in self.store.read()
                        if (not scope or f.scope.casefold() == scope.casefold())
                        and (not by_kind or f.kind == by_kind[2])]
                return "\n".join(rows) or "没有匹配的长期记忆。"
            if command in ("取消记忆", "取消保存"):
                return "已取消候选。"
            if not approved:
                return "受保护问答未启用，不保存新记忆。"
            if confirm:
                if not previous or command.split() not in (["确认保存", previous.code], ["确认记住", previous.code]):
                    return "候选未匹配或已过期，请重新提出。"
                memory.update(self.store, previous.previous, previous.fact)
                return "已保存，仅在范围匹配的受保护问答中参考。"
            if not save:
                return HELP
            body = save[2].strip(" ：:，,。")
            typed = TYPED.fullmatch(body)
            style = STYLE.fullmatch(body) or HABIT.fullmatch(body)
            if body.startswith("我的偏好是"):
                scope, kind, value = "回答", "偏好", body[5:]
            elif typed:
                scope, kind, value = typed.groups()
            elif style:
                scope, value = style.groups()
                kind = "偏好"
            elif body.startswith(("我喜欢", "我偏好", "我习惯")):
                scope, kind, value = "回答", "偏好", body[3:]
            else:
                return HELP
            fact = memory.Fact(scope, kind, value.strip(" ：:，,。"))
            safe(fact)
            old = next((f for f in self.store.read() if f.key == fact.key), None)
            if old == fact:
                return "已有相同记忆。"
            if save[1] in ("更正", "纠正", "修改记忆", "把") and not old:
                return "没有可更正的对应记忆。"
            code = secrets.token_hex(3)
            self.pending = Candidate(old, fact, code, time.monotonic() + 300)
            action = "替换" if old else "新增"
            return (f"拟{action}「{scope}」{kind}：{fact.value}\n仅供受保护问答按范围参考。"
                    f"5 分钟内回复「确认保存 {code}」，或发「取消保存」。")
        except (ValueError, TypeError, OSError, RecursionError):
            return "未处理或转发。请检查是否有敏感内容、指令、过长文本或存储异常。"


if __name__ == "__main__":
    os.umask(0o077)
    try:
        files = Files(pmo.STATE)
        {"export": files.export, "import": files.restore}[sys.argv[1]]()
    except (IndexError, KeyError, ValueError, OSError, TypeError, RecursionError):
        sys.exit("迁移失败，请核对目录权限、目标冲突与条目格式。")
    print("已完成本地迁移步骤。")
