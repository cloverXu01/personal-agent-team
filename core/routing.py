"""Topic-scoped role and model choices, independent of any transport."""
import re

PAIR = re.compile(r"^[@＠]([\w-]+)\s*[@＠]([\w-]+)[ ：:]+(.+)", re.S)
PREFIX = re.compile(r"^(协作|联合复核|独立复核|单次|[@＠]复核)[ ：:]+(.+)", re.S)
COMPLEX = re.compile(
    r"独立复核|交叉检查|(?:起草|草拟|拟定|编写|设计).{0,60}(?:复核|校验|审查|检查)|"
    r"(?:比较|对比|评估|权衡|分析|取舍).{0,80}(?:风险|成本|利弊|取舍|建议|方案|决策)|"
    r"(?:风险|成本|利弊).{0,40}(?:方案|建议|决策)|(?:复杂|深入|深度)(?:分析|决策|推理|论证)|"
    r"independent review|compare .{1,80}(?:risks|trade.?offs|options)", re.I | re.S)


def plan(text, names):
    """Return text for the existing mention parser, plus an optional reviewer role."""
    prefix = PREFIX.fullmatch(text)
    if prefix:
        text = prefix[2].strip()
    pair = PAIR.fullmatch(text)
    if pair and all(name.lower() in names for name in pair.group(1, 2)):
        writer, reviewer = (names[name.lower()] for name in pair.group(1, 2))
        if writer == reviewer or not pair[3].strip():
            raise ValueError
        return "@" + writer + " " + pair[3], reviewer
    if prefix:
        return text, None if prefix[1] == "单次" else "supervisor"
    if re.match(r"^[@＠](?:监督员|测试员|supervisor|qa)[ ：:]+\S", text, re.I):
        return text, "qa" if re.match(r"^[@＠](?:监督员|supervisor)", text, re.I) else "supervisor"
    return text, "supervisor" if COMPLEX.search(text) else None


# Natural controls are anchored to the owner's entire request. Never inspect
# reference facts, model output, quoted examples or arbitrary embedded commands.
ONCE = re.compile(r"^(?:仅?这次|仅?本次|仅?这一轮|仅?本轮|单次指定)\s*[,，]?\s*")
TOPIC = re.compile(r"^(?:在)?(?:当前|这个|本)话题(?:里|内|中)?\s*[,，]?\s*")
LIST = re.compile(
    r"(?:请|帮我|给我|你|我|这里|目前|现在|当前|都|的|有|能用|可用|可选|可以|能|可|已|在|支持|接入|哪些|"
    r"什么|哪种|哪个|几个|多少|所有|全部|各自|各个?|每个|分别|都用|用的?|是|查看|看下|看看|列出|列一下|"
    r"展示|怎么|切换|选择|配置|默认|模型|型号|引擎|角色|列表|清单|分工|职责|和|及|呢|吗|啊|[，, ])|"
    r"(?:list|show|which|what)(?: me| the| your| all| are| available| supported| models?| roles?| engines?)+", re.I)


def inventory(text, roles):
    phrase = text.strip(" 。？?！!")
    for row in roles.values():
        phrase = re.sub(re.escape(row["names"][0]), "角色", phrase, flags=re.I)
    if len(phrase) > 100 or not re.search(r"模型|型号|引擎|角色|models?|roles?|engines?", phrase, re.I):
        return False
    return not LIST.sub("", phrase)


def selection(text, roles, models, *, aliases=None):
    """Return (role, model, once, body) or None. None model resets a role pin."""
    phrase = text.strip().rstrip("。")
    once = bool(ONCE.match(phrase))
    topic = bool(TOPIC.match(phrase))
    phrase = TOPIC.sub("", ONCE.sub("", phrase))
    if once:
        phrase = phrase.removeprefix("临时").strip()
    phrase = re.sub(r"^(?:切换|更换)(?:模型|型号)(?:到|为|成|[:： ])\s*", "切换到", phrase)
    names = {n.lower(): key for key, row in roles.items() for n in (key, row["names"][0])}
    who = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    move = re.fullmatch(rf"(?:请)?(?:切换到|切到|换成|改用|选择|让|用|请)\s*[@＠]?({who})", phrase, re.I)
    if move and not once:
        return names[move[1].lower()], "", False, ""
    if once:
        role_once = re.fullmatch(rf"(?:用|让|请)?[@＠]?({who})[：:，, ]+(.+)", phrase, re.I | re.S)
        if role_once and not role_once[2].startswith(("用", "使用", "改用")):
            return names[role_once[1].lower()], "", True, role_once[2].strip()
    if inventory(phrase, roles):
        return None
    match = re.fullmatch(
        rf"(?:请)?(?:把|让|将|给)?\s*[@＠]?({who})?\s*(?:的)?(?:模型|型号)?\s*"
        r"(切换到|切换为|切到|改用|换成|改成|切回|恢复|使用|用|指定)\s*(?:模型|型号)?\s*"
        r"([a-z]+ +[0-9]+(?:\.[0-9]+)+|[^：:，,\s]+)(?:[：:，,\s]+(.+))?", phrase, re.I | re.S)
    if match and match[2] in ("用", "使用") and re.match(r"(?:一|两|三|中文|英文|表格|简短|通俗|一句|简洁|更|列表|项目符号)", match[3]):
        # A format request after a role mention is not a model identifier.
        match = None
    if match and (once or topic or match[1] or phrase.startswith(("模型", "型号", "切换到", "切到", "切换为", "改用模型", "使用模型", "指定模型"))):
        role = names.get((match[1] or "").lower())
        choice, body = match[3], (match[4] or "").strip()
        if choice == "自动" and role and not once and not body:
            return role, None, False, ""
        if choice not in models and aliases:
            choice = aliases.get(choice.casefold().replace(" ", "-"), choice)
        if choice not in models or once and not body or not once and body:
            raise ValueError
        return role, choice, once, body
    named = re.fullmatch(rf"(?:请|让|请让|用|[@＠])?({who})[ :：，,]*(.+)", phrase, re.I | re.S)
    if named and (once or topic or phrase.startswith(("请", "让"))):
        return names[named[1].lower()], "", once, named[2].strip()
    if once and phrase.startswith(("用", "指定", "让", "使用", "@", "＠")):
        raise ValueError
    return None


def resolve(approved, default, overrides, writer, reviewer, once=None):
    """Look up only supplied, approved handles. A one-off applies to the writer."""
    def route(role, choice=None):
        model = choice or overrides.get(role, overrides.get(None, default))
        return role, model, approved[model]

    draft = route(writer, once)
    routes = {"draft": draft, "revise": draft}
    if reviewer:
        routes["review"] = route(reviewer)
    return routes
