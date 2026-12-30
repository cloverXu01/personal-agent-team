"""Bind one existing local Orca bot. No accounts, credentials, or chat data are copied."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TAG = "<!-- team-router:v2 -->"
SOUL = """你是我的个人 PMO，负责在当前话题中按需调度和跟踪任务。收到消息先读 skills/team-router/SKILL.md。本人点名时实际调用对应工具，不模拟作答。问答和派单分别按 team/team.py roles 的路由与 agents 的能力选择。项目操作先确认目标。本人说“菜单”时列出角色、引擎和当前选择。

角色：@助理、@项目经理、@架构师、@工程师、@研究员、@测试员、@监督员、@知识官。用 @AgentID 点名。问答查 agents，项目派单还可使用 doctor 列出的 Orca worker。允许组合，续问只继承本话题，可说“切回自动”。对话和执行要区分。只有成功回执才报告完成。

通用方法在 team/core/，项目规则与任务状态按 team/AGENTS.md。不要在通用方法里保存机器路径、账号或项目私密资料。飞书消息只在原会话答复；只有本人私聊可访问本人资料或委派工作。"""
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("folder", nargs="?", default="pmo")
p.add_argument("--apply", action="store_true")
a = p.parse_args()
base = (Path.home() / ".orca/bots").resolve()
bot = (base / a.folder).resolve()
if bot.parent != base or not (bot / "bot.json").is_file():
    p.error("请选择一个已存在的本地 Bot。")
soul = bot / "SOUL.md"
old = soul.read_text(encoding="utf-8")
if soul.is_symlink() or (bot/"skills").is_symlink():
    p.error("不修改重定向的身份或技能目录。")
backup = bot / "SOUL.before-team-v2.md"
if TAG not in old and ("## Never" not in old or backup.exists()):
    p.error("已有自定义身份或同名备份，请先手工合并。")
links = {bot/"team": ROOT}
custom = [ROOT/"adapters/orca/team-router", *sorted((ROOT/"skills").glob("team-*"))]
for src in custom:
    links[bot/"skills"/src.name] = src
for item in "shared calendar task doc drive wiki im minutes sheets base".split():
    src = Path.home()/".agents/skills"/("lark-"+item)
    if (src/"SKILL.md").is_file():
        links[bot/"skills"/src.name] = src
runtime = ("team.py", "AGENTS.md", "README.md", "Orca快速开始.md",
           "example/练习材料.md", "example/验收参考.md", "core/roles.json",
           "core/协作约定.md", "adapters/routes.json", "adapters/local_cli.py", "adapters/agents.py", "adapters/orca/team-router/SKILL.md",
           "tasks/模板.md", "tasks/看板.md",
           "knowledge/模板.md", "memory/长期.md", "reviews/候选.md",
           "skills/team-agenda/SKILL.md", "skills/team-delivery/SKILL.md",
           "skills/team-evidence/SKILL.md", "skills/team-distill/SKILL.md")
copies = {}
for dst, src in links.items():
    if dst.is_symlink() and dst.resolve() != src.resolve():
        p.error("已有其他链接："+str(dst))
    if src == ROOT or src in custom:
        paths = runtime if src == ROOT else ("SKILL.md",)
        if dst.exists() and not dst.is_symlink() and not (dst/".pmo-managed.json").is_file():
            p.error("非安装器管理目录："+str(dst))
        previous = {} if dst.is_symlink() or not dst.exists() else json.loads(
            (dst/".pmo-managed.json").read_text(encoding="utf-8"))
        content = {}
        for rel in paths:
            f = src/rel
            if not f.resolve().is_relative_to(ROOT):
                p.error("源文件越界："+rel)
            content[rel] = f.read_bytes()
            if dst.is_symlink():
                continue
            target = dst/rel
            if target.is_symlink() or not target.resolve().is_relative_to(dst) or any(
                    parent.is_symlink() for parent in target.parents if parent.is_relative_to(dst)):
                p.error("目标含链接："+str(target))
            if target.exists() and target.read_bytes() != content[rel] and (
                    hashlib.sha256(target.read_bytes()).hexdigest() != previous.get(rel)):
                p.error("本地有改动，请先合并："+str(target))
        copies[dst] = content
        print("安装运行副本", dst.name, len(paths))
    elif dst.exists() and not dst.is_symlink():
        p.error("已有其他同名项："+str(dst))

def write_copy(folder, content):
    hashes = {key:hashlib.sha256(data).hexdigest() for key,data in content.items()}
    for name,data in {**content, ".pmo-managed.json":json.dumps(hashes).encode()}.items():
        path = folder/name
        path.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, path)

if a.apply:
    (bot/"skills").mkdir(exist_ok=True)
    for dst,src in links.items():
        if dst in copies:
            if dst.is_symlink() or not dst.exists():
                staging = Path(tempfile.mkdtemp(dir=dst.parent))
                write_copy(staging, copies[dst])
                if dst.is_symlink():
                    dst.unlink()
                try:
                    staging.rename(dst)
                except OSError:
                    if not dst.exists():
                        dst.symlink_to(src, target_is_directory=True)
                    raise
            else:
                write_copy(dst,copies[dst])
        elif not dst.is_symlink():
            dst.symlink_to(src, target_is_directory=True)
    if TAG in old:
        # Update only the two stock instructions above the marker in existing v2 bots.
        instructions, marker, rest = old.partition(TAG)
        instructions = instructions.replace('日常文字问答、整理、润色交 PiCode；代码与复杂问题交 Codex 或 Claude Code；', '问答和派单分别按 team/team.py roles 的路由与 agents 的能力选择。')
        instructions = instructions.replace('引擎：@PiCode、@Codex、@Claude、@TraeX。', '用 @AgentID 点名。问答查 agents，项目派单还可使用 doctor 列出的 Orca worker。')
        new = instructions + marker + rest
    else:
        with backup.open("x",encoding="utf-8") as f:
            f.write(old)
        new = old.splitlines()[0]+"\n\n"+SOUL+"\n\n"+TAG+"\n\n## Never"+old.split("## Never",1)[1]
    if new != old:
        temp = bot/"SOUL.team.tmp"
        with temp.open("x",encoding="utf-8") as f:
            f.write(new)
        os.replace(temp,soul)
    print("已绑定",bot.name)
