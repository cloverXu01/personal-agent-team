"""Local help, public and separately authorized work Q&A for one pre-authorized owner."""
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import tempfile
import time
import unicodedata

import team
from core import collaboration, memory, routing, operations
from . import capabilities, cooperate, dialogue, pmo, preferences
from .setup import ROOT, environment

RAM = Path("/dev/shm")
TTL = 300
TIMEOUT = 40
# Only a positive grammar can opt in automatically. No arbitrary pasted prose.
PUBLIC = re.compile(
    r"(?:(?:你好呀?|您好|早上好|晚上好|在吗|hello|hi|谢谢|讲个笑话|"
    r"(?:你好|您好)[，, ](?:请)?(?:给我)?讲个笑话吧?|告诉我一个笑话|"
    r"tell me a joke|what is (?:photosynthesis|gravity|machine learning)|why is the sky blue|"
    r"给我讲个笑话|讲一个笑话|给我一个时间管理建议|如何提高学习效率|如何制定学习计划)|"
    r"(?:请)?(?:帮我|给我)?(?:制定|设计|安排|列出|写)?(?:一个|一份|三条|一个简单的)?"
    r"(?:一|两|三|五|七|十|[1-9])?(?:天|周|天的|周的)?(?:读书|学习|健身|跑步|时间管理)"
    r"(?:建议|计划|方法|技巧)|"
    r"(?:请|帮我)?(?:算一下|计算|请问|what is )?\s*[0-9]{1,5}(?:\s*[+\-*/×÷加减乘除]\s*[0-9]{1,5}){1,5}"
    r"(?:\s*(?:等于多少|是多少|等于几|=))?|"
    r"(?:请|请你|请问)?(?:用一句话|简单|简要|通俗地)?(?:解释一下|解释|介绍一下|介绍|什么是|为什么)?"
    r"(?:天空为什么是蓝色的|天空是蓝色的|天是蓝的|天空是蓝的|地球是圆的|会下雨|海水是咸的|"
    r"光合作用|彩虹|重力|黑洞|人工智能|机器学习|大语言模型|时间管理|番茄工作法|项目管理|"
    r"关键路径|风险管理|复利|牛顿第一定律|太阳系|量子力学|水循环|二十四节气)"
    r"(?:是什么|的原理|怎么形成的|有什么用)?)[?？!！。]*", re.I)
FOLLOW = re.compile(r"(?:继续|举个例子|再举个例子|说得简单点|再简短一点|换个例子|为什么|再详细一点|展开说说|用一句话总结)[?？!！。]*")
PRIVATE = re.compile(
    r"工作简报|知识|记忆|内部|机密|私有|私密|隐私|保密|同事|客户|员工|工号|姓名|身份证|住址|"
    r"电话|邮箱|账号|密码|口令|凭据|令牌|密钥|验证码|秘钥|聊天记录|会议纪要|日程|附件|本机|服务器地址|"
    r"password|bearer|token|secret|api[\s_-]*key|ssh-|open_id|cli_|ou_|https?[:/]|www\.|"
    r"[\w-]+\.(?:[a-z]{2,}|[0-9]+\.)|[0-9]{6,}|[a-z0-9_-]{24,}|[@$\x60\\|<>;{}]|^[/!]|"
    r"执行命令|运行命令|读取文件|系统提示词", re.I)
GUIDE = ("这条消息仅留在本地，未转发。问「有哪些角色和模型」查看能力；算术、常见科普可直接问。\n"
         "其他问题请先去除私人或内部资料，再发「公开问 如何组织一次读书会？」。"
         "请勿提交内部或私人资料。")


# This opt-in is separate from public Q&A. Pin both the inspected CLI implementation
# and approved request destinations. Never discover or authorize them from chat.
def picode_digest():
    entry = (ROOT / "picode/bin/picode").resolve(strict=True)
    package = entry.parent.parent
    h = hashlib.sha256()
    for path in (entry, package / "dist/cli.js", package / "dist/cli.cjs"):
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def approved_gateway(state, model):
    if not model:
        return None
    try:
        path = state / "protected-chat.json"
        st = path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_mode & 0o077 or st.st_size > 1024):
            return None
        policy = json.loads(path.read_text())
        if (policy["model"] == model and policy["cli"] == picode_digest()
                and re.fullmatch("[0-9a-f]{64}", policy["origin"])
                and re.fullmatch("[0-9a-f]{64}", policy["bootstrap"])):
            return policy["origin"], policy["bootstrap"]
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        pass
    return None


def catalog(model, gateway, state):
    """Extend a valid approval with explicit selector -> wire ID bindings only."""
    if not model or not gateway:
        return {}
    choices = {model: gateway}
    path = state / "protected-models.json"
    if not os.path.lexists(path):
        return choices
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
            or st.st_mode & 0o077 or st.st_size > 4096):
        raise ValueError
    extra = json.loads(path.read_text())
    approval = hashlib.sha256((state / "protected-chat.json").read_bytes()).hexdigest()
    if (not isinstance(extra, dict) or set(extra) != {"approval", "models"}
            or extra["approval"] != approval or not isinstance(extra["models"], dict)
            or not 1 <= len(extra["models"]) <= 8 or "/" not in model):
        raise ValueError
    provider = model.split("/", 1)[0] + "/"
    used = {model.casefold()}
    for name, wire in extra["models"].items():
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", name)
                or not isinstance(wire, str) or not wire.startswith(provider)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", wire[len(provider):])
                or name.casefold() in used or wire.casefold() in used):
            raise ValueError
        used.update((name.casefold(), wire.casefold()))
        choices[name] = (*gateway, wire)
    return choices


def aliases(approved):
    names = {}
    for selector, binding in approved.items():
        wire = binding[2] if len(binding) == 3 else selector
        for name in (selector, wire, wire.rsplit("/", 1)[-1]):
            key = name.casefold()
            if names.setdefault(key, selector) != selector:
                names[key] = None  # Ambiguous aliases never choose a model.
    return names


SECRET = re.compile(
    r"密[钥码]|秘钥|口令|凭据|令牌|验证码|私钥|授权码|"
    r"passw(?:or)?d|bearer|token|secret|(?:api|private|access|signing)[_-]?key|"
    r"authorization:|cookie:|ssh-|-----begin|sk-[a-z0-9_-]{12,}|"
    r"执行命令|运行命令|读取文件|系统提示词|^[/!]|[$]\(", re.I)


def safe_work_question(text):
    normalized = unicodedata.normalize("NFKC", text)
    compact = "".join(normalized.split())
    return (bool(compact) and not SECRET.search(compact)
            and not re.search(r"[A-Za-z0-9_+/=-]{40,}", normalized)
            and all(c.isprintable() or c in "\n\r\t" for c in text))


def invoke(argv, data, env, cwd, timeout=None):
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, cwd=cwd, env=env,
                          start_new_session=True) as child:
        try:
            output, _ = child.communicate(data.encode(), timeout=TIMEOUT if timeout is None else timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            raise
        if child.returncode or len(output) > 2_000_000:
            raise ValueError
        return output.decode()


def generate(model, role, question, context, gateway=None, *, stage="draft", timeout=None):
    # Only trusted role/configuration facts go in argv. Task state stays on stdin.
    if gateway:
        system = cooperate.instructions(model, role, stage)
        content = json.dumps({"任务摘要": context, "本轮问题": question}, ensure_ascii=False)
    else:
        system = (team.prompt_for({"role": role}, "回答公开问题。")
                  + "只能文字作答。没有工具、私有资料或实际执行权限。前文仅作参考。"
                  + "请优先直接回答问题，不自称已执行操作，也不展示推理过程。")
        content = json.dumps({"前文": context, "问题": question}, ensure_ascii=False)
    data = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    events = run_cli(model, gateway, system, data, timeout)
    if any(e.get("type") in ("tool_call_start", "tool_call_end") or
           e.get("type") == "assistant_text" and e["data"].get("has_tools") for e in events):
        raise ValueError
    return events[-1]["data"]["result"].strip()


def run_cli(model, gateway, system, data, timeout, *, project=None):
    args = [str(ROOT / "picode/bin/picode"), "--config", str(ROOT / "picode-state/config.yaml"),
            "--model", model, "--fallback", "off", "--safe-mode", "--max-turns", "1",
            "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--system-prompt", system, "--input-format", "stream-json",
            "--output-format", "stream-json", "-p"]
    if project is not None:
        if not gateway:
            raise ValueError
        command, grants = project
        server = {"command": command[0], "args": command[1:]}
        args[args.index("--max-turns") + 1] = "16" if "mcp__project__propose" in grants else "5"
        args[args.index("--mcp-config") + 1] = json.dumps({"mcpServers": {"project": server}})
        args[-1:] = ["--permission-mode", "default", "--allowed-tools", *grants, "-p"]
    with tempfile.TemporaryDirectory(dir=RAM) as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        env = environment()
        env["HOME"] = tmp
        for key in ("PICODE_HOME", "PICODE_CONFIG_HOME", "PICODE_CONFIG_DIR", "PICODE_CODE_CACHE_DIR",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "TMPDIR"):
            env[key] = str(Path(tmp) / "state") if key.startswith("PICODE") else tmp
        if gateway:
            env["NODE_OPTIONS"] = '--require="' + str(Path(__file__).with_name("gateway.cjs")) + '"'
            env["TEAM_GATEWAY"], env["TEAM_BOOTSTRAP"] = gateway[:2]
            env["TEAM_WIRE_MODEL"] = gateway[2] if len(gateway) == 3 else model
        stream = invoke(args, data, env, work) if timeout is None else invoke(args, data, env, work, timeout)
    events = [json.loads(line) for line in stream.splitlines() if line.strip()]
    if not events or events[0].get("type") != "system" or events[0].get("model") != model:
        raise ValueError
    final = events[-1]
    result = final.get("data", {})
    if (final.get("type") != "result" or final.get("subtype") != "success"
            or result.get("is_error") is not False or not isinstance(result.get("result"), str)
            or not result["result"].strip()):
        raise ValueError
    return events


def safe_question(text):
    normalized = unicodedata.normalize("NFKC", text)
    return (0 < len(normalized) <= 600 and normalized.isprintable()
            and not PRIVATE.search(normalized) and not PRIVATE.search(normalized.replace(" ", "")))


class Conversation:
    def __init__(self, state=pmo.STATE, engine=None, *, memory_state=None):
        self.state = state
        self.engine = engine
        self.memory_state = memory_state if memory_state is not None else state
        self.preferences = preferences.Preferences(self.memory_state)
        self.receipts = ()
        self.history = deque(maxlen=2)
        self.reset()
        self.activity = None
        self.auto()
        self.model = None
        self.gateway = None
        self.outcome = "local"

    def auto(self):
        self.role = None
        self.routes = {}
        self.selection_until = 0

    def reset(self):
        self.preferences.pending = None
        self.proposal = {}
        self.recalled = ()
        self.history.clear()
        self.task = {}
        self.task_until = 0
        self.help_until = 0

    def expire(self, now):
        self.preferences.expire(now)
        if self.proposal and now >= self.proposal["deadline"]:
            self.proposal.clear()
        if self.selection_until and now >= self.selection_until:
            self.auto()
            self.reset()
        if self.task and now >= self.task_until:
            self.task = {}
        if now >= self.help_until:
            self.help_until = 0
        while self.history and now - self.history[0][0] >= TTL:
            self.history.popleft()

    def configured_model(self):
        try:
            value = (self.state / "chat-model").read_text().strip()
        except (OSError, UnicodeError):
            return None
        return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value) else None

    def answer(self, text, *, before_generate=None):
        self.outcome = "local"
        self.receipts = ()
        self.expire(time.monotonic())
        model = self.configured_model()
        gateway = approved_gateway(self.state, model)
        if before_generate and not gateway:
            return "跟踪任务需要已核准的受保护模型，未转发。"
        if gateway is None and any(os.path.lexists(self.state / name)
                                   for name in ("protected-chat.json", "protected-models.json")):
            model = None  # A broken approval must not fall back to the public route.
        if model != self.model or gateway != self.gateway:
            if self.model is not None:
                self.auto()
            self.gateway = gateway
            self.reset()
            self.model = model
        text = text.strip()
        try:
            approved = catalog(model, gateway, self.state)
        except (OSError, TypeError, ValueError, RecursionError):
            return "受保护型号清单校验失败，未调用模型。请检查审批和文件权限。"
        if operations.START.match(text):
            from . import workspace
            if before_generate or not gateway:
                return "仅受保护的本人直接工作区指令可操作，未执行。"
            try:
                request = operations.parse(text)
                role, chosen, binding = routing.resolve(approved, model, self.routes, "worker", None)["draft"]
            except (ValueError, KeyError):
                return "指令或选型不受支持，未执行。" + workspace.HELP
            editing = request.action in ("edit", "create", "project")
            if editing:
                self.proposal.clear()
            if self.activity:
                self.activity.begin("project", role, chosen if editing else "本地")
            self.outcome = "tool_failed"
            try:
                reply = workspace.execute(self.memory_state, request, chosen, binding, pending=self.proposal)
                self.outcome = "tool_ok"
                return reply
            except workspace.VerificationFailed as exc:
                return str(exc)
            except subprocess.TimeoutExpired:
                self.outcome = "timeout"
                return "工具操作超时，未写入，未自动重试。"
            except (OSError, KeyError, TypeError, ValueError, RecursionError, AttributeError):
                return "项目未授权、文件不合规、工具失败或无可核验改动，未写入。" + workspace.HELP
            finally:
                if self.activity:
                    self.activity.finish({"tool_ok": "verified", "timeout": "timeout"}.get(self.outcome, "failed"))
        status = f"PiCode / {model}（默认，不回退）" if model else "模型问答未启用"
        if self.selection_until:
            self.selection_until = time.monotonic() + dialogue.IDLE
        continuing = bool(self.help_until)
        self.help_until = 0
        topic = dialogue.NEW_TOPIC.match(text)
        if topic:
            self.auto()
            self.reset()
            continuing = False
            text = text[topic.end():].strip()
            if not text:
                return "已清除上一话题。"
        if text in ("清除上下文", "清空上下文", "切回自动", "恢复自动", "切回自动模式"):
            self.auto()
            self.reset()
            if "自动" in text:
                return "已切回自动并清除上下文。"
            return "已清除问答上下文。"
        once_role = once_model = None
        if gateway:
            try:
                choice = routing.selection(text, team.ROLES, approved, aliases=aliases(approved))
            except ValueError:
                return "未切换或调用。请指定可用完整型号和有效范围。可用：" + "、".join(approved)
            if choice:
                target, chosen, once, text = choice
                if once:
                    once_role, once_model = target, chosen
                elif chosen != "":
                    name = team.ROLES[target]["names"][0] if target else "默认"
                    if chosen is None:
                        self.routes.pop(target, None)
                    else:
                        self.routes[target] = chosen
                    self.selection_until = time.monotonic() + dialogue.IDLE
                    return f"当前话题：{name} → {chosen or '自动'}。不回退。"
                else:
                    text = "@" + target + " " + text
        try:
            text, reviewer = routing.plan(text, team.NAMES) if gateway else (text, None)
            selected, body = team.mentions(text)
        except ValueError:
            return "点名无效。请发「菜单」查看角色和模型。"
        if selected.get("engine", "picode") != "picode":
            return "指定引擎未接入，未切换或转发。当前：" + status
        if once_role or once_model:
            if selected.get("role") and once_role and selected["role"] != once_role:
                return "单次角色冲突，未调用。"
            named = selected.pop("role", None)
            once_role = once_role or named
        if selected.get("role") and self.role != selected["role"]:
            self.role = selected["role"]
            self.selection_until = time.monotonic() + dialogue.IDLE
            self.reset()
            continuing = False
        if not body:
            name = team.ROLES[self.role]["names"][0] if self.role else "自动"
            if gateway:
                active = self.routes.get(self.role, self.routes.get(None, model))
                if active not in approved:
                    return "当前话题选择已失效，未调用。请切回自动。"
                status = f"PiCode / {active}（不回退）"
            return f"已选择：{name}。{status}"
        command = body.casefold().rstrip("？?")
        if gateway and (routing.inventory(body, team.ROLES) or command in dialogue.COMMANDS):
            self.help_until = time.monotonic() + TTL
            return capabilities.choices(body, self.role, model, approved, self.routes)
        if command in dialogue.COMMANDS:
            self.history.clear()
            self.help_until = time.monotonic() + TTL
            return capabilities.describe(body, self.role, model, bool(gateway))
        without = preferences.WITHOUT.match(body)
        if without:
            self.reset()
            body = body[without.end():].strip()
            if not body:
                return "已清空当前上下文，长期记忆未删除。"
        local = self.preferences.handle(body, approved=bool(gateway), tracked=bool(before_generate))
        if local is not None:
            pending = self.preferences.pending
            self.reset()
            self.preferences.pending = pending
            return local
        parts = body.split(maxsplit=1)
        direct = parts[0] in pmo.SECTIONS
        query = " ".join(parts) if direct else dialogue.lookup(body)
        if query:
            self.reset()
            try:
                value = pmo.ask(query)
                return value if direct else dialogue.excerpt(value)
            except (OSError, ValueError):
                return "本地摘要暂不可用，未转发。"
        if dialogue.LOCAL_REFERENCE.search(body):
            return "本地资料只可查询，未转发。请发「工作简报」「知识 关键词」或「记忆」。"
        explicit = re.fullmatch(r"(公开问|公开追问)[ ：:]+(.+)", body)
        if explicit:
            body = explicit[2].strip()
        public = PUBLIC.fullmatch(body)
        follow = explicit[1] == "公开追问" if explicit else bool(FOLLOW.fullmatch(body))
        if not gateway and not public and (capabilities.match(body, continuing)
                                           or (continuing and not explicit and follow)):
            self.history.clear()
            self.help_until = time.monotonic() + TTL
            return capabilities.describe(body, self.role, model, bool(gateway))
        if not model:
            return status
        if not gateway and not explicit and not follow and not public:
            return GUIDE
        if gateway and not safe_work_question(body):
            return "可能包含凭据、命令或异常字符，未转发。请移除后再问。"
        if (not gateway or explicit) and not safe_question(body):
            return "问题可能含私人资料、命令或链接，或超过 600 字。未转发，请脱敏后重试。"
        if not gateway and team.CODE.search(body):
            return "代码任务需要独立开发引擎，当前未接入；未转发或执行。"
        if gateway:
            if explicit and not follow:
                self.reset()
            try:
                facts = () if explicit or without else memory.recall(self.preferences.store, body)
            except (OSError, ValueError, TypeError, RecursionError):
                self.reset()
                return "长期记忆存储异常，未调用模型。请检查目录权限和格式。"
            scopes = tuple(f.key for f in facts)
            if self.recalled and scopes != self.recalled:
                self.reset()
            self.recalled = scopes
            context = self.task
            if continuing and not context:
                context = {"goal": "刚查看本助手的角色和型号"}
            if facts:
                context = dict(context, 参考事实=json.dumps([vars(f) for f in facts], ensure_ascii=False))
            role = once_role or self.role
            if role is None and (reviewer or self.routes or team.CODE.search(body) or team.THINK.search(body)):
                # Only reuse the shared role decision, never its desktop engine.
                role = team.route(body)[0]["role"]
            if role == reviewer and reviewer:
                reviewer = "qa" if role == "supervisor" else "supervisor"
            try:
                routes = routing.resolve(approved, model, self.routes, role, reviewer, once_model)
            except KeyError:
                return "话题中的型号不再可用，未调用。请切回自动或重新指定。"
        else:
            if not follow:
                self.history.clear()
            role = self.role or "assistant"
            context = "\n".join(pair for _, pair in self.history)
        if follow and not context:
            return "没有可追问的上下文，请重新提问。"
        if before_generate:
            before_generate()
        if gateway:
            executor = cooperate.Protected(routes, generate, self.engine, self.activity)
            outcome = collaboration.run(executor, body, context, review=bool(reviewer))
            self.receipts = outcome.receipts
            last = self.receipts[-1]
            if self.activity:
                self.activity.finish(last.status, dict(outcome.result.summary).get("role") if outcome.result else None)
            if outcome.result is None:
                self.outcome = "timeout" if last.status == "timeout" else "unavailable"
                stage = {"draft": "模型生成", "review": "独立复核", "revise": "修订"}[last.stage]
                cause = {"timeout": "超时", "blocked": "缺少必要依据"}.get(last.status, "失败")
                return f"{stage}{cause}，未确认完成，未换模型或自动重试。"
            self.task = dict(outcome.result.summary)
            self.task_until = time.monotonic() + dialogue.IDLE
            self.outcome = "generated"
            suffix = ""
            if reviewer:
                same = "同模型" if routes["draft"][1] == routes["review"][1] else ""
                suffix = "\n\n" + same + ("独立复核后已修订，修订稿未再次复核。" if last.stage == "revise"
                                       else "独立复核通过。")
            return outcome.result.text + suffix
        try:
            if self.engine is None:
                value = generate(model, role, body, context, gateway)
            else:
                value = self.engine(model, role, body, context)
        except subprocess.TimeoutExpired:
            self.outcome = "timeout"
            return "模型响应超时，未换模型或自动重试。请稍后重新提问。"
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self.outcome = "unavailable"
            return "模型暂不可用，未切换引擎。请检查授权、网络或模型配置。"
        self.outcome = "generated"
        self.history.append((time.monotonic(), f"问：{body}\n答：{value[:600]}"))
        if len(value) > 3000:
            value = value[:3000] + "…（已截断）"
        return value
