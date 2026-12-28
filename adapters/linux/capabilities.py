"""Read-only help for the owner channel. No engine discovery or message history."""
import re
import unicodedata

import team

# Match subjects and intent independently, including mixed Chinese/English text.
# These patterns only select a local answer; they never grant model access.
SUBJECT = re.compile(
    r"角色|智能体|助手|助理|机器人|岗位|团队成员|引擎|模型|型号|大模|版本|工具|功能|能力|本领|指令|命令|用法|"
    r"(?a:\b(?:agents?|bots?|assistants?|roles?|engines?|models?|llms?|tools?|"
    r"capabilities|commands?|features?|skills?|picode|codex|claude|traex?|deepseek)\b)")
INTENT = re.compile(
    r"什么|啥|哪|几|多少|谁|怎么|怎样|如何|支持|接[了入]|可用|可以|能用|能做|能干|能选|"
    r"切换|更换|换成|选用|选择|使用|当前|现在|目前|默认|正在|介绍|列[一出下]|查看|分别|清单|列表|"
    r"用的|在用|(?a:\b(?:what|which|who|how|can|are|is|list|show|tell|"
    r"available|supports?|supported|connected|enabled|running|current|default|switch|change|select|use)\b)")
HELP = re.compile(
    r"菜单|帮助|你是谁|(?:你|您)(?:们)?(?:都|还|到底)?(?:会(?:干|做)?(?:啥|什么)|能(?:做|干|帮我做)(?:点|些)?(?:什么|啥|嘛)|"
    r"可以做什么|能帮我做什么|能帮我什么|擅长什么|怎么用)|怎么用你|介绍一下你?自己|"
    r"你好[, ]请介绍一下自己|请介绍一下你自己|我选了谁|我在用什么|你用的是啥|你用的是什么|[我你]?(?:当前|现在|正在|目前)(?:用|选)的?是?哪[个种位]|"
    r"(?:help|menu|who are you|what can you do(?: for me)?|what do you do|what can you help (?:me )?with|how (?:do i|can i|to) use you|"
    r"introduce yourself|what are you running)")
DETAIL = re.compile(
    r"职责|分别|负责|分工|擅长|能干|能做|可以做|有什么用|做什么|区别|展开|详细|"
    r"responsibilit|duties|what (?:can|do) (?:they|each)|differences?")
MORE = re.compile(
    r"(?:那|那么|还有|其他|其它|别的|然后|具体|再|又|现在|目前|当前)*(?:呢|吗|谁|哪些|哪个|哪些能用|"
    r"(?:怎么|如何|怎样)(?:换|切|选|用|切换)(?:呢|啊)?|能换吗|能用吗|继续|展开说说|详细一点|举个例子|"
    r"它们呢|他们呢|(?:他们|它们)?(?:各自|分别)?(?:负责什么|能做什么|有什么区别|做什么|能干嘛))|"
    r"(?:what about (?:the )?others|and (?:now|the others)|which one(?: am i using)?|how (?:can i|do i|to) (?:switch|change|use|choose)"
    r"(?: it| them)?|tell me more|what (?:can they do|are their responsibilities))")


def match(text, continuing):
    text = unicodedata.normalize("NFKC", text).casefold().strip(" \t?!。,.")
    if not text or len(text) > 240 or not text.isprintable():
        return False
    # Domain questions about tools/models are not questions about this bot.
    if re.search(r"(?:训练|构建|设计|搭建|比较|评估|开发|部署|管理|推荐|优化|分析|"
                 r"train|build|design|evaluate|recommend|deploy|compare).{0,30}(?:工具|模型|团队|机器人|"
                 r"models?|tools?|bots?|agents?)", text):
        return False
    subject = SUBJECT.search(text) or any(row["names"][0].casefold() in text for row in team.ROLES.values())
    return bool(HELP.fullmatch(text) or SUBJECT.fullmatch(text)
                or (subject and (INTENT.search(text) or DETAIL.search(text) or text.endswith("呢")))
                or (continuing and MORE.fullmatch(text)))


def describe(text, role, model, protected):
    names = [row["names"][0] for row in team.ROLES.values()]
    current = team.ROLES[role]["names"][0] if role else (
        "自动（按任务选择）" if protected else f"自动（{team.ROLES['assistant']['names'][0]}）")
    status = (f"引擎：PiCode；型号：{model}（唯一配置，不回退）。"
              if model else "模型问答未启用，当前没有可用型号。")
    engine = "共用同一问答引擎" if model else "仅定义回答视角"
    lines = [f"当前角色：{current}。{status}",
             f"{len(names)} 个角色{engine}，不是独立模型：" + "、".join("@" + n for n in names),
             "发「@PMO」固定角色，发「切回自动」恢复自动选择。"
             "未核准型号须由部署者验证。Codex、Claude、TraeX 未接入。",
             "不执行命令或派单。「工作简报」「知识」「记忆」只查本地。"]
    if DETAIL.search(text.casefold()) or text.casefold().strip("？?！!。") in ("继续", "举个例子", "tell me more"):
        lines.extend(f"@{row['names'][0]}：{row['instruction']}" for row in team.ROLES.values())
    else:
        lines.append("问「各自负责什么」看分工。")
    if protected:
        lines.append("发「协作：任务」或「@助理 @监督员 任务」独立复核；「单次：任务」只答一次。"
                     "发「记住：周报偏好为先写结论」后按提示确认；发「查看长期记忆」或「忘记周报偏好」。")
        lines.extend(["已启用受保护的工作问答，直接提问即可，例如「给我一份评审准备清单」。"
                      "仅在内存保留任务摘要和草稿，空闲 30 分钟过期。发「换题」或「清除上下文」重置。",
                      "@PiCode 只指定当前引擎。请勿发送密钥或口令。"])
    elif model:
        lines.extend(["@PiCode 只指定当前引擎。直接问「为什么天空是蓝色的？」；其他公开内容发「公开问 如何组织一次读书会？」",
                      "追问用「再简短一点」或「公开追问 …」，最多两轮、五分钟。发「清除上下文」重置。"
                      "请勿发送私人或内部资料。"])
    return "\n".join(lines)


def choices(text, role, default, approved, overrides):
    name = team.ROLES[role]["names"][0] if role else "自动"
    current = overrides.get(role, overrides.get(None, default))
    if any(value not in approved for value in overrides.values()):
        return "话题中的型号不再可用，请切回自动。可用：" + "、".join(approved)
    count = "唯一核准型号" if len(approved) == 1 else "核准型号"
    lines = [f"当前角色：{name}；PiCode / {current}。{count}：" + "、".join(approved) + "。不回退。"]
    if re.search("角色|roles?|分工|职责|分别|各自", text, re.I) or any(
            row["names"][0] in text for row in team.ROLES.values()):
        for key, row in team.ROLES.items():
            assigned = overrides.get(key, overrides.get(None, default))
            lines.append(f"@{row['names'][0]} · {assigned}：{'、'.join(row['names'][1:])}")
        lines.append("角色代表文字职责，不授予执行权限。")
    elif text.casefold() in ("菜单", "帮助", "help", "menu", "agents"):
        lines.append(describe(text, role, default, True).split("\n", 1)[1])
    if text.casefold() in ("菜单", "帮助", "help", "menu"):
        lines.append("项目副本需先开通。发「工作区：列出文件」「请在工作区检查实现和测试并提出修改」「项目 demo：查看 Git diff」。跨文件修改先看差异再确认。")
    example = next((name for name in approved if name != default), default)
    lines.append(f"「这次让助理用 {example}：任务」仅本次；「本话题让监督员用 {example}」"
                 "指定复核角色的型号；「切回自动」重置。问「进度」或「在线吗」查最近活动。")
    return "\n".join(lines)
