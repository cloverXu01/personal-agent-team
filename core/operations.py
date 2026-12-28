"""Positive, transport-independent grants from one authenticated, direct message."""
from dataclasses import dataclass
import re

PROJECT = r"[a-z][a-z0-9_-]{0,30}"
FILE = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,60}\.(?:py|md|txt)"
START = re.compile(rf"^(?:请)?(?:帮我)?(?:在)?(?:(?:默认)?工作区|项目\s+({PROJECT}))(?:里|中)?[ ：:，,]*")
DENY = re.compile(
    r"不用|无需|不必|别跑|不跑|不要|不要跑|不执行|不要修改|跳过|取消|禁止|删除|移除|清空|覆盖|发送|外发|上传|发布|部署|推送|提交|联网|下载|安装|命令|终端|凭据|"
    r"重命名|转发|仅举例|(?:shell|bash|sudo|push|publish|delete|deploy|curl|wget|"
    r"commit|send|remove|exec|https?:|ssh|\.env)|[/\\~$;|&\x60<>]|\.\.", re.I)


@dataclass(frozen=True)
class Request:
    project: str
    action: str
    file: str = ""
    instruction: str = ""
    tests: bool = False


def parse(text):
    start = START.match(text)
    if not start:
        return None
    project = start[1] or "default"
    body = re.sub(r"^(?:请)?(?:帮我)?", "", text[start.end():]).strip().rstrip("。！")
    if not text.isprintable() or len(text) > 800 or DENY.search(body):
        raise ValueError
    for action, pattern in (
        ("list", r"(?:列出|查看|看看|列一下)(?:所有|全部)?文件(?:列表)?"),
        ("status", r"(?:查看|看看|检查)? *(?:git *)?(?:状态|status)"),
        ("diff", r"(?:查看|看看|检查)? *(?:git *)?(?:改动|差异|变更|diff)"),
        ("test", r"(?:运行|执行|跑一下|跑|跑一遍)?(?:全部|单元)?测试|unittest"),
        ("build", r"(?:运行|执行)?(?:构建|编译|语法检查)"),
    ):
        if re.fullmatch(pattern, body, re.I):
            return Request(project, action)
    search = re.fullmatch(r"(?:搜索|查找|搜一下|搜)\s*([\w. -]{1,60})", body)
    if search:
        return Request(project, "search", instruction=search[1])
    read = re.fullmatch(rf"(?:读取|查看|打开|读一下|看看)\s*({FILE})", body)
    if read:
        return Request(project, "read", read[1])
    write = re.fullmatch(rf"(创建|新建|修改|编辑|修复|更新)\s*({FILE})(?:[ ：:，,、]+(.+))?", body)
    if not write or re.search(FILE, write[3] or ""):
        raise ValueError
    return Request(project, "create" if write[1] in ("新建", "创建") else "edit",
                   write[2], body, bool(re.search(r"(?:运行|执行|跑一下|跑|跑一遍)(?:全部|单元)?测试", body)))
