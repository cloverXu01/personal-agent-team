"""Single-message authority. Natural project goals do not grant a write."""
from dataclasses import dataclass
import re

PROJECT = r"[a-z][a-z0-9_-]{0,30}"
PART = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,60}"
FILE = (rf"(?:{PART}/){{0,7}}{PART}(?:\.{PART}){{0,3}}\."
        r"(?:py|pyi|js|mjs|cjs|mts|cts|jsx|ts|tsx|java|go|rs|c|cpp|h|hpp|css|html|sql|"
        r"json|toml|ini|cfg|yaml|yml|xml|md|txt)")
START = re.compile(rf"^(?:请)?(?:帮我)?(?P<loc>在|进入|打开)?(?:(?:默认)?工作区|项目 +(?P<name>{PROJECT})(?![a-zA-Z0-9_-]))"
                   r"(?(loc) *(?:里|中|内)?[ ：:，,]*| *[：:] *)")
DENY = re.compile(
    r"删除|移除|清空|覆盖|发送|外发|上传|发布|部署|推送|提交|联网|下载|安装|命令|终端|凭据|"
    r"重命名|转发|仅举例|(?:shell|bash|sudo|push|publish|delete|deploy|curl|wget|"
    r"commit|send|remove|\bexec\b|https?:|ssh|\.env)|[\\~$;|&\x60<>]|\.\.|(?<![a-z0-9_-])/|/\.|//", re.I)
TEST = re.compile(r"(?:运行|执行|跑一下|跑|跑一遍)(?:全部|项目|单元)?测试")
EXCLUDE = {"node_modules", "venv", "__pycache__", "vendor", "dist", "build"}


def valid(name):
    return (isinstance(name, str) and len(name) <= 180 and re.fullmatch(FILE, name)
            and not EXCLUDE.intersection(name.split("/"))
            and not re.search(r"(?i)credential|password|secret|id_rsa|token|private[_-]?key", name))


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
    project = start["name"] or "default"
    body = re.sub(r"^(?:请)?(?:帮我)?", "", text[start.end():]).strip().rstrip("。！")
    if not body or not text.isprintable() or len(text) > 1000 or DENY.search(body):
        raise ValueError
    confirm = re.fullmatch(r"确认应用 +([a-f0-9]{8})", body)
    if confirm:
        return Request(project, "confirm", instruction=confirm[1])
    for action, pattern in (
        ("list", r"(?:列出|查看|看看|列一下)(?:所有|全部)?文件(?:列表)?"),
        ("status", r"(?:查看|看看|检查)? *(?:git *)?(?:状态|status)"),
        ("diff", r"(?:查看|看看|检查)? *(?:git *)?(?:改动|差异|变更|diff)"),
        ("test", r"(?:运行|执行|跑一下|跑|跑一遍)?(?:全部|项目|单元)?测试|unittest"),
        ("build", r"(?:运行|执行)?(?:构建|编译|语法检查)"),
    ):
        if re.fullmatch(pattern, body, re.I):
            return Request(project, action)
    search = re.fullmatch(r"(?:搜索|查找|搜一下|搜)\s*([\w. -]{1,60})", body)
    if search:
        return Request(project, "search", instruction=search[1])
    for path in re.findall(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+", body):
        if not valid(path):
            raise ValueError
    read = re.fullmatch(rf"(?:读取|查看|打开|读一下|看看)\s*({FILE})", body)
    if read and valid(read[1]):
        return Request(project, "read", read[1])
    write = re.fullmatch(rf"(创建|新建|修改|编辑|修复|更新)\s*({FILE})(?:[ ：:，,、]+(.+))?", body)
    tests = bool(TEST.search(body))
    # Negative or advisory language can never trigger the direct-write path.
    if re.search(r"不用|无需|不必|不跑|别跑|不执行|不要|跳过|取消|禁止|仅分析|只读|只看|能否|如何|怎么|举例", body):
        write, tests = None, False
    if write and valid(write[2]) and not re.search(FILE, write[3] or ""):
        return Request(project, "create" if write[1] in ("新建", "创建") else "edit",
                       write[2], body, tests)
    if re.match(r"(?:修改|创建|读取|新建|编辑) *[A-Za-z0-9_.-]+\.", body) and not re.search(FILE, body):
        raise ValueError
    # The model can inspect an enrolled copy and propose a patch, never apply it.
    return Request(project, "project", instruction=body, tests=tests)
