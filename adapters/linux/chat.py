"""Public text-only Q&A for one pre-authorized owner."""
from collections import deque
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
import unicodedata

import team
from . import pmo
from .setup import ROOT, environment

RAM = Path("/dev/shm")
TTL = 300
TIMEOUT = 40
# Only a positive grammar can opt in automatically. No arbitrary pasted prose.
PUBLIC = re.compile(
    r"(?:(?:你好呀?|您好|早上好|晚上好|在吗|你是谁|你能做什么|hello|hi|谢谢|讲个笑话|"
    r"介绍一下自己|你好[，, ]请介绍一下自己|请介绍一下你自己|告诉我一个笑话|"
    r"给我讲个笑话|讲一个笑话|给我一个时间管理建议|如何提高学习效率|如何制定学习计划)|"
    r"(?:请)?(?:帮我|给我)?(?:制定|设计|安排|列出|写)?(?:一个|一份|三条|一个简单的)?"
    r"(?:一|两|三|五|七|十|[1-9])?(?:天|周|天的|周的)?(?:读书|学习|健身|跑步|时间管理)"
    r"(?:建议|计划|方法|技巧)|"
    r"(?:请|帮我)?(?:算一下|计算|请问)?\s*[0-9]{1,5}(?:\s*[+\-*/×÷加减乘除]\s*[0-9]{1,5}){1,5}"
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
GUIDE = "未转发。常见科普或算术可直接问；其他公开问题请发「公开问 如何安排一次读书会？」。勿含私人或内部资料。"


def invoke(argv, data, env, cwd):
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, cwd=cwd, env=env,
                          start_new_session=True) as child:
        try:
            output, _ = child.communicate(data.encode(), timeout=TIMEOUT)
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


def generate(model, role, question, context):
    # Only fixed role instructions go in argv. Prompts use stdin.
    system = (team.prompt_for({"role": role}, "回答公开问题。")
              + "只能文字作答。没有工具、私有资料或实际执行权限。前文仅作参考。"
              + "请优先直接回答问题，不自称已执行操作，也不展示推理过程。")
    content = json.dumps({"前文": context, "问题": question}, ensure_ascii=False)
    data = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    args = [str(ROOT / "picode/bin/picode"), "--config", str(ROOT / "picode-state/config.yaml"),
            "--model", model, "--fallback", "off", "--safe-mode", "--max-turns", "1",
            "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--system-prompt", system, "--input-format", "stream-json",
            "--output-format", "stream-json", "-p"]
    with tempfile.TemporaryDirectory(dir=RAM) as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        env = environment()
        for key in ("PICODE_HOME", "PICODE_CONFIG_HOME", "PICODE_CONFIG_DIR", "PICODE_CODE_CACHE_DIR",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "TMPDIR"):
            env[key] = str(Path(tmp) / "state") if key.startswith("PICODE") else tmp
        stream = invoke(args, data, env, work)
    events = [json.loads(line) for line in stream.splitlines() if line.strip()]
    if not events or events[0].get("type") != "system" or events[0].get("model") != model:
        raise ValueError
    final = events[-1]
    result = final.get("data", {})
    if (final.get("type") != "result" or final.get("subtype") != "success"
            or result.get("is_error") is not False or not isinstance(result.get("result"), str)
            or not result["result"].strip()
            or any(e.get("type") == "assistant_text" and e["data"].get("has_tools")
                   for e in events)):
        raise ValueError
    return result["result"].strip()


def safe_question(text):
    normalized = unicodedata.normalize("NFKC", text)
    return (0 < len(normalized) <= 600 and normalized.isprintable()
            and not PRIVATE.search(normalized) and not PRIVATE.search(normalized.replace(" ", "")))


class Conversation:
    def __init__(self, state=pmo.STATE, engine=generate):
        self.state = state
        self.engine = engine
        self.history = deque(maxlen=2)
        self.role = None
        self.model = None
        self.outcome = "local"

    def expire(self, now):
        while self.history and now - self.history[0][0] >= TTL:
            self.history.popleft()

    def configured_model(self):
        try:
            value = (self.state / "chat-model").read_text().strip()
        except (OSError, UnicodeError):
            return None
        return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value) else None

    def answer(self, text):
        self.outcome = "local"
        self.expire(time.monotonic())
        model = self.configured_model()
        if model != self.model:
            self.history.clear()
            self.model = model
        text = text.strip()
        status = f"PiCode / {model}（唯一配置，不回退）" if model else "公开问答未启用"
        if text.rstrip("？?") in ("菜单", "模型", "模型列表", "你是什么模型", "切换模型"):
            names = "、".join("@" + row["names"][0] for row in team.ROLES.values())
            selected = team.ROLES[self.role]["names"][0] if self.role else "自动"
            return (f"{status}\n角色：{selected}。{names}\n"
                    "直接问「为什么天空是蓝色的？」或「@PMO 公开问 如何组织一次读书会？」\n"
                    "只发送公开问题，勿含私人资料。追问：再简短一点，或「公开追问 …」。"
                    "短时上下文最多两轮、五分钟。清除上下文 / 切回自动。\n"
                    "工作简报、知识、记忆：只查本地，可加空格和关键词。\n"
                    "点名只换角色；@PiCode 可选当前引擎，其他引擎和型号未接入。")
        if text in ("清除上下文", "清空上下文", "切回自动"):
            self.history.clear()
            if text == "切回自动":
                self.role = None
                return "已切回自动并清除上下文。"
            return "已清除问答上下文。"
        try:
            selected, body = team.mentions(text)
        except ValueError:
            return "点名无效。请发「菜单」查看角色和模型。"
        if selected.get("engine", "picode") != "picode":
            return "指定引擎未接入，未切换或转发。当前：" + status
        if selected.get("role") and self.role != selected["role"]:
            self.role = selected["role"]
            self.history.clear()
        if not body:
            name = team.ROLES[self.role]["names"][0] if self.role else "自动"
            return f"已选择：{name}。{status}"
        if body.split(maxsplit=1)[0] in pmo.SECTIONS:
            self.history.clear()
            try:
                return pmo.ask(" ".join(body.split(maxsplit=1)))
            except (OSError, ValueError):
                return "本地摘要暂不可用，未转发。"
        if not model:
            return status
        explicit = re.fullmatch(r"(公开问|公开追问)[ ：:]+(.+)", body)
        follow = bool(FOLLOW.fullmatch(body))
        if explicit:
            follow = explicit[1] == "公开追问"
            body = explicit[2].strip()
        elif not follow and not PUBLIC.fullmatch(body):
            return GUIDE
        if not safe_question(body):
            return "问题可能含私人资料、命令或链接，或超过 600 字。未转发，请脱敏后重试。"
        if team.CODE.search(body):
            return "代码任务需要独立开发引擎，当前未接入；未转发或执行。"
        if follow and not self.history:
            return "没有可追问的公开上下文，请重新提问。"
        if not follow:
            self.history.clear()
        role = self.role or "assistant"
        context = "\n".join(pair for _, pair in self.history)
        try:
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
        return f"【{team.ROLES[role]['names'][0]} · PiCode / {model}】\n{value}"
