# 个人小队

一套能带走的 8 角色工作约定、4 个通用技能和可选的本地调度脚本。已绑定的 Orca 用户可以在个人 PMO 的新对话里发「菜单」。

## 换电脑、模型或入口

|要保留的能力|依赖|迁移方法|
|---|---|---|
|职责、决策原则、工作流|能阅读文本的助手|直接使用 [通用版](通用版.md)，无需安装；单会话不等于独立验收。|
|离线点名预览及重新导出|Python 3.11+ 标准库|在仓库根目录运行下方命令，不访问模型。|
|实际问答|所选引擎的 CLI 和登录|检查 adapters/routes.json，使用 ask --run。默认日常用 PiCode，开发用 Codex，复杂分析用 Claude Code；可在本机配置其他非交互 CLI。|
|后台派单、飞书私聊|Orca、相应 CLI、工作区和飞书连接器|依照 [Orca 指南](Orca快速开始.md) 在新主机单独配置。迁移飞书前先停旧主机监听，避免两个入口同时处理。|

通用版是给其他助手的规则文档，不能让普通聊天窗口直接访问本机或飞书。问答脚本不保存跨轮上下文；由宿主负责会话记忆。文本 CLI 支持标准输入和纯文本输出时可直接配置。交互式程序或专有协议需要包装器。Orca 配置以 macOS 为实测环境。

仓库只包含模板。个人历史、知识卡、私有偏好和飞书凭据不会随 Git 同步。需要迁移记录时，单独备份 Bot 内的 team/.local/ 和本人希望保留的记忆，账号在目标设备重新登录。

通用版由 core/ 和 skills/ 生成；规则变更后可运行 python3 team.py export --out 新版.md 比较后更新。输出路径必须是新文件。

## 接入自己的 Agent

**已有 Orca worker** 可直接用目标工作区已注册的 ID。运行 `python3 team.py doctor` 查看本机发现的 ID。以下命令在 Orca 协调会话中预览派单，把 `my-worker` 换成实际 ID，加 `--run` 才会启动。自定义 worker 在实际启动前会按目标工作区核对，未注册或宿主不可用时停止。

```bash
python3 team.py dispatch example/练习材料.md --role qa --agent my-worker --worktree current
```

**本地文字问答** 可在运行目录创建 `.local/agents.json`。下例用自定义 CLI 做测试员的问答，将该角色的项目派单单独交给 Orca。把命令和 worker ID 换为本机实际值。只用已有 Orca worker 时可以只配 `dispatch_routes`，只用命令行问答时可以只配 `agents` 和 `routes`。

```json
{
  "agents": {
    "review-cli": {
      "command": ["my-review-cli", "--text"],
      "levels": ["daily", "deep", "code"]
    }
  },
  "routes": {"qa": "review-cli"},
  "dispatch_routes": {"qa": "my-worker"}
}
```

```bash
python3 team.py agents
python3 team.py roles
python3 team.py ask example/练习材料.md --role qa
```

`routes` 覆盖角色的默认引擎，`dispatch_routes` 只覆盖派单。也可以在同一个 Agent 定义中用 `worker` 指定 Orca ID。自定义 Agent 的 `levels` 默认包含全部三种任务，可按能力收窄。保留默认配置时，原有四种引擎的点名、任务分级、回执及限制继续生效。

`command` 是本机操作者维护的固定参数数组。脚本在临时目录中直接启动进程，把本轮提示经 stdin 写入，按退出码和 stdout 的非空纯文本判定结果，超时 240 秒。程序应配置为非交互、只回答文字，项目写入走 Orca 派单。程序名应在 PATH 上或使用绝对路径。模型、权限和档位由该 CLI 的固定参数或其本机配置决定。纯文本协议不提供用量，回执将其保留为未知。配置仅保存在本机，安装到 Bot 后使用 **Bot 主目录的 `team/.local/agents.json`**；更新安装器会保留该文件。

## 飞书入口

Orca 的 Feishu 连接器可以把本人私聊送到同一个 PMO，复用同一份角色和 Agent 路由。新环境需在 Bot 的 Connectors 中绑定自己的飞书应用，完成配对并核验来回消息。连接器登录、可调用的 Agent 和飞书文档或日历的访问权限分别配置。[接入与验证](Orca快速开始.md#飞书)

## 如何点名

|希望做什么|直接这样说|
|---|---|
|日常文字|帮我把下面的想法整理成三条待办：……|
|指定工具与角色|@Claude @架构师 比较两个缓存策略，列出会改变推荐的条件|
|编码|@Codex @工程师 在我指定的项目中复现并修复这个报错，给测试结果|
|测试|@测试员 只检查边界条件，列出漏测项|
|追问|沿用上面的标准再检查第二版|
|结束点名|切回自动|

[操作和迁移](Orca快速开始.md) · [通用约定](core/协作约定.md) · [角色](core/roles.json) · [本机路由](adapters/routes.json) · [开源调研](选型与落地.md)

**拷走什么？** 只迁方法：core/、skills/、各类空白模板；迁移运行工具：再加 team.py 和 adapters/。独立对话的历史由入口管理，工具仅收到本轮问题及必要摘要。临时上下文、私人记录、认证信息不属于公共方法。设备迁移时需要重新配置服务登录。

```bash
python3 team.py roles
python3 team.py doctor
python3 team.py ask <<'INPUT'
@架构师 比较两种索引设计
INPUT
```

最后一条仅预览，加入 --run 才调用。Python 3.11+。旧的 .codex/agents/ 保留作单工具兼容模板，不再是通用职责的来源。
