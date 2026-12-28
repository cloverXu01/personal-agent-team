"""Volatile, content-free activity for one serial workflow and concurrent readers."""
from dataclasses import dataclass
from threading import Lock
from time import monotonic


@dataclass(frozen=True)
class Step:
    stage: str
    role: str
    model: str
    started: float


class Activity:
    def __init__(self, label, clock=monotonic):
        self.label, self.clock = label, clock
        self.lock = Lock()
        self.steps = ()
        self.status = ""
        self.changed = 0

    def begin(self, stage, role, model):
        with self.lock:
            if stage in ("draft", "project"):
                self.steps = ()
            self.changed = self.clock()
            self.steps += (Step(stage, role, model, self.changed),)
            self.status = "waiting"

    def finish(self, status, writer=None):
        with self.lock:
            if self.steps:
                if writer:
                    self.steps = tuple(Step(s.stage, s.role or writer, s.model, s.started)
                                       for s in self.steps)
                self.status = status
                self.changed = self.clock()

    def describe(self, *, brief=False):
        with self.lock:
            steps, status, changed = self.steps, self.status, self.changed
        now = self.clock()
        if not steps or (status != "waiting" and now - changed >= 1800):
            return "服务在线；暂无近期模型活动，不能据此判断模型可用。"
        end = now if status == "waiting" else changed
        phases = {"project": "工作区", "draft": "起草", "review": "复核", "revise": "修订"}
        states = {"verified": "已核验", "ok": "已生成", "pass": "复核通过", "blocked": "复核受阻",
                  "timeout": "超时", "failed": "失败", "waiting": "等待模型返回，尚未收到完整响应"}
        if steps[-1].stage == "project":
            states["waiting"] = "等待工具核验"
        def phase(step):
            return phases[step.stage] + "·" + self.label(step.role) + "/" + step.model
        path = " → ".join(map(phase, steps)) if brief else phase(steps[-1])
        detail = f"{path}，{states[status]}，用时 {end - steps[0].started:.1f} 秒"
        if brief:
            return detail
        return f"服务在线；{detail}。最近活动：{int(now - changed)} 秒前" + (
            "进入该阶段。" if status == "waiting" else "本次处理结束。")
