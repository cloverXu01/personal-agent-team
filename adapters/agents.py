"""Agent capabilities and machine-local overrides shared by the CLI and the Orca bot."""
from dataclasses import dataclass, replace
import json
import re


LEVELS = frozenset(("daily", "code", "deep"))
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
ALIASES = {"claude code": "claude", "traex": "trae"}
LEGACY_FALLBACK = {"worker": "codex", "architect": "claude"}


@dataclass(frozen=True)
class Agent:
    # Built-in text protocols retain their own argv, output and usage parsers.
    protocol: str = ""
    command: tuple[str, ...] = ()
    worker: str = ""
    levels: frozenset[str] = LEVELS


BUILTINS = {
    "claude": Agent(protocol="claude", worker="claude"),
    "codex": Agent(protocol="codex", worker="codex"),
    "picode": Agent(protocol="picode", levels=frozenset(("daily",))),
    "trae": Agent(protocol="trae", worker="trae", levels=frozenset(("daily",))),
}


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def configured_agent(name, spec, base):
    if not isinstance(spec, dict) or spec.keys() - {"command", "worker", "levels"}:
        raise ValueError(f"{name} 仅接受 command、worker 和 levels。")
    levels = spec.get("levels", list(base.levels))
    if not isinstance(levels, list) or not levels or not all(isinstance(v, str) and v in LEVELS for v in levels):
        raise ValueError(f"{name} 的 levels 只能包含 daily、deep、code。")
    command = spec.get("command", [])
    if not isinstance(command, list) or not all(isinstance(v, str) and "\x00" not in v for v in command):
        raise ValueError(f"{name} 的 command 必须是参数数组。")
    if "command" in spec and (not command or not command[0].strip() or base.protocol):
        raise ValueError(f"{name} 需要有效的自定义命令和独立于内置协议的 ID。")
    worker = spec.get("worker", base.worker)
    if "worker" in spec and not valid_id(worker):
        raise ValueError(f"{name} 的 worker 必须是 Orca Agent ID。")
    if not (base.protocol or command or worker):
        raise ValueError(f"{name} 需要 command 或 worker。")
    return replace(base, command=tuple(command), worker=worker, levels=frozenset(levels))


def load_catalog(routes_file, local_file, role_names, role_ids):
    agents = BUILTINS.copy()
    routes = json.loads(routes_file.read_text(encoding="utf-8"))
    if not isinstance(routes, dict):
        raise ValueError("角色路由必须是对象。")
    dispatch_routes = {}
    if local_file.exists():
        local = json.loads(local_file.read_text(encoding="utf-8"))
        if not isinstance(local, dict) or local.keys() - {"agents", "routes", "dispatch_routes"}:
            raise ValueError(".local/agents.json 仅接受 agents、routes 和 dispatch_routes。")
        entries = local.get("agents", {})
        overrides = local.get("routes", {})
        dispatch_routes = local.get("dispatch_routes", {})
        if not all(isinstance(value, dict) for value in (entries, overrides, dispatch_routes)):
            raise ValueError("Agent 配置和角色路由必须是对象。")
        for name, spec in entries.items():
            if not valid_id(name) or name in role_names or name in ALIASES:
                raise ValueError("无效或冲突的 Agent ID。")
            agents[name] = configured_agent(name, spec, agents.get(name, Agent()))
        if (overrides.keys() | dispatch_routes.keys()) - role_ids:
            raise ValueError("routes 包含未知角色。")
        routes.update(overrides)
    if not all(valid_id(v) for v in (*routes.values(), *dispatch_routes.values())):
        raise ValueError("角色路由必须使用 Agent ID。")
    return agents, routes, {**routes, **dispatch_routes}


def resolve(agents, name, dispatch):
    name = ALIASES.get(name, name)
    if not valid_id(name):
        raise ValueError("无效的 Agent ID。")
    agent = agents.get(name)
    if agent is None:
        if dispatch:
            # A preview is offline. Before a real dispatch the host checks this ID.
            return Agent(worker=name)
        raise ValueError(f"{name} 没有问答适配。请在 .local/agents.json 配置 command。")
    if dispatch and not agent.worker:
        raise ValueError(f"{name} 未配置 Orca 工作区派单。")
    if not dispatch and not (agent.protocol or agent.command):
        raise ValueError(f"{name} 仅支持 Orca 派单，未配置问答 command。")
    return agent
