# 在独立 Linux 用户服务中验证 Orca

[官方无界面服务](https://github.com/stablyai/orca/blob/v1.4.324/docs/site/content/docs/remote-servers.mdx)包含 orcad、Node 和 `orca-ide`。这版支持在服务器上托管 Bot、工作区和任务，且[飞书连接器](https://github.com/stablyai/orca/blob/v1.4.324/docs/connectors/feishu-lark-beta.md)可在服务器运行。能运行宿主并不代表已配好 Bot、Agent、凭据存储或连接器。

本例是刻意隔离的验收环境。仅在独立网络命名空间的回环地址监听，拒绝公网，不生成启动配对链接，不授予桌面控制。CLI 通过该配置的本地 Unix 套接字查询。宿主机的回环端口与沙箱内不同，不可从客户端直连。只挂载独立 profile、发行包、系统程序和最小环境，不挂载原项目、SSH、现有 PMO、模型或飞书配置。它不收取线上消息，也没有消息到终端的入口。

## 初次安装

适用环境：Linux x86_64、glibc、合并 /usr、Python 3.10+、systemd 用户管理器及 cgroup v2、允许创建非特权用户命名空间的 Bubblewrap。使用本人独占的本地文件系统，不能共享 profile、从其他入口运行同一服务或指向已有目录。下例在仓库根目录运行；如目标机不能直连，可从可信设备仅传经校验的官方包及下列通用脚本，到目标复核摘要。勿传主目录、工作区或令牌。

```sh
set -eu
umask 077
base="$HOME/.local/share/personal-team-orca"
units="$HOME/.config/systemd/user"
src=adapters/orca/linux
unit=personal-team-orca.service
test "$(uname -m)" = x86_64
test "$(systemctl --user show "$unit" -p LoadState --value)" = not-found
test "$(loginctl show-user "$(id -u)" -p Linger --value)" = yes
test -x /usr/bin/bwrap
mkdir -p "$HOME/.local/share" "$units"
mkdir "$base"
mkdir "$base/profile" "$base/releases" "$base/releases/1.4.324" "$base/stage"
archive="$base/stage/orca-server-linux-x64.tar.gz"
curl --proto '=https' --proto-redir '=https' -fsSL -o "$archive" \
  https://github.com/stablyai/orca/releases/download/v1.4.324/orca-server-linux-x64.tar.gz
printf '%s  %s\n' 'd7fd0b130f3731cd451f0a308643bd5bbc0cc6eb8107d7c18a18f0240bfec140' "$archive" | sha256sum -c -
tar --no-same-owner -xzf "$archive" -C "$base/releases/1.4.324" --strip-components=1
ln -s releases/1.4.324 "$base/current"
printf 'runner:x:%s:%s:Orca:/profile:/bin/sh\n' "$(id -u)" "$(id -g)" > "$base/passwd"
printf '127.0.0.1 localhost orca-local\n::1 localhost\n' > "$base/hosts"
install -m 600 "$src/isolated-orca.sh" "$src/orca_guard.py" "$base/"
sh "$base/isolated-orca.sh" version
systemd-analyze --user verify "$src/$unit"
test ! -L "$units/$unit"
(set -C; cat "$src/$unit" > "$units/$unit")
systemctl --user daemon-reload
systemctl --user start "$unit"
```

版本和 SHA-256 取自[固定发行版](https://github.com/stablyai/orca/releases/tag/v1.4.324)资产摘要与同版校验清单。其他架构、版本、目录布局或 CLI 选项需要重新验证，不能只改版本号。

## 检查和恢复

```sh
sh "$base/isolated-orca.sh" status | python3 -c 'import json,sys; s=json.load(sys.stdin)["result"]; print(s["runtime"]["state"], s["graph"]["state"]); assert s["runtime"]["reachable"] and s["graph"]["state"]=="ready"'
sh "$base/isolated-orca.sh" agents | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["result"]["agents"]))'
sh "$base/isolated-orca.sh" bots | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["result"]["bots"]))'
systemctl --user enable "$unit"
systemctl --user restart "$unit"
systemctl --user is-enabled "$unit"
systemctl --user is-active "$unit"
```

在新的登录会话中重新设置 `base` 和 `unit` 并复查。核对本单元 cgroup 内 orcad 进程的网络命名空间只有回环接口，所有 TCP 监听均为回环；只查宿主机端口不足以验证。不要共享原始 status、配对链接或日志。用户管理器启用 linger、单元 enabled 并经过服务级重启，不等同于实测整机重启。

每次启动的 PID 命名空间不同，异常退出后 orcad 可能拒绝上一次的实例锁。仅在这个独占目录中，`orca_guard.py` 通过服务 cgroup、启动标识、内部 PID、命名空间、profile 和发行包 Node 文件身份确认锁归属，记录摘要。下一次启动须拿到独占租约且旧记录摘要完全相同，才保留该记录为 `previous-orcad.lock` 并启动。未知锁、活跃租约、校验失败均停止，不强制清锁。若观察阶段失败，先停本单元并确认没有其他持有者，再由维护者按官方说明检查；不要循环强启。可用 `python3 -I -B adapters/orca/linux/test_orca_guard.py` 在临时目录验证拒绝路径。

## 验收边界

- 在隔离目录只导入通用角色、路由、技能和空模板。用合成工作区、协调终端和任务核验创建、列出及重启后可读。固定输入运行 `team.py ask` 仅验证路由预览，不带 `--run`。任务账本、Bot 长期记忆、模型问答是三种不同状态。
- [原生 Bot Agent 列表](https://github.com/stablyai/orca/blob/v1.4.324/src/shared/bots/core/bot-agents.ts)中的 `pi` 使用 `pi` 程序，不能用其他 CLI 冒名替换。测试版本拒绝 `picode` 型号枚举，有协调者时派单返回 `agent_unconfigured`。没有工作者交付或独立复核。浏览器能力不可用。已有独立 PMO 的合成 SDK 测试不证明 Orca 原生 Bot 可用。
- 下一步需审核兼容的 Agent 适配和受保护模型出口，另行核准配对、凭据存储及工具范围，再由本人选择已授权 Agent 创建 Bot。不要把登录外部模型当作默认补救。先用无真实凭据的合成收件与发送拦截验证本人门禁、去重、不同工作者回执、跨会话记忆纠正和遗忘、工具拒绝，再安排单一消费者切换。配对相当于授予终端访问权，不属于本部署。不要同时运行两个同应用监听器。

## 外部 PMO 写 Orca 任务账本：隔离验证

可以复用本机的分工。原 [team-router](../team-router/SKILL.md) 让宿主协调，`team.py ask --run` 选择 CLI 做文字问答，而 `team.py dispatch --run` 单独启动 Orca worker，明确拒绝 PiCode。Linux 验证沿用 `team.route`，调用现有 PMO 的 `chat.approved_gateway → chat.generate → dialogue.unpack`，保留受保护通道校验、标准输入、工具禁用、超时和禁回退，未直接照搬本机的通用 CLI 参数。

**为什么不注册一个原生 PiCode？** 在官方 1.4.324 中：

- [插件扩展点](https://github.com/stablyai/orca/blob/v1.4.324/src/shared/plugins/contributions/plugin-contribution-points.ts)的 `agentHarnesses` 仍要求为空。官方 CLI 能校验通过新建的主题样例，给同一清单加一个 harness 后报 `plugin_invalid`。MCP 工具和事件插件不能替代 Agent。
- [ACP 启动表](https://github.com/stablyai/orca/blob/v1.4.324/src/main/agent-acp/acp-launch-registry.ts)和 Bot 名单只列内置适配。某些已支持的 Agent 可以自配模型提供方，这不等同于给 Orca 注册一个新 CLI。[worker 命令别名](https://github.com/stablyai/orca/blob/v1.4.324/src/main/runtime/orchestration/workers/launch/configured-worker-agent-selector.ts)仍解析为已知 Agent。不要借用 `pi`、`dsh` 或其他 ID，也不要把现有网关凭据放入另一个客户端。
- 独立测试中，原生型号查询报 `invalid_argument`；用有效协调者和 `worker-start --agent picode` 得到 `agent_unconfigured`。下面的验证只创建协调者账目，不请求启动 worker。

在已安装上述服务文件且已授权[独立 PMO 受保护问答](../../linux/README.md)的 Linux 环境运行。**会真实调用一次已批准模型**，只接受固定开关，不接受题目或消息：

```sh
python3 -I -B adapters/orca/linux/probe_ledger.py --synthetic
```

脚本创建临时目录和另一套无网络、无配对、无 Bot 的 orcad，不连接常驻实例。协调终端仅运行固定的等待程序以持有本地句柄。宿主用官方 `run-create → task-create → task-update` 记账，在终端关闭后用新的 `task-list --full` 核对同一 Run 内每个任务的 ID、题目、状态和结果。故意错误的本地样例必须记为失败；随机排期题须由真实 PiCode 返回正确数字并通过独立乘法校验才记完成。仅写合成题和本地构造的摘要，不把模型原文当命令或回执。退出后清除临时环境。

这些是**外部协调者核对并登记的结果**，没有原生 Dispatch、worker 回报或独立 Agent 复核。脚本不接入线上飞书，不提供从隔离环境向外调用模型的接口。

## 常驻账本与唯一飞书入口

与上述临时实验分开，按[显式任务跟踪](../../linux/README.md#可选显式任务跟踪)初始化常驻服务。外部 PMO 通过相同的隔离参数和官方本地 CLI 使用专用的 `PMO-Ledger-v1` Run。服务重启后的旧终端可能已断开；无其他在线终端时，首次写入创建只等待的终端并用 `run-use` 继续原 Run。遇到同名 Run、不同活跃协调者或不完整列表时停止写入，勿强制接管。停用 Orca 不影响普通问答，未确认状态在恢复后按编号核对。

生产路径不运行临时验收脚本、不向 Orca 写题目或结果。模型仍在原受保护入口外部运行；Orca 不获得模型认证、飞书凭据、消息、网络配对或模型工具权限。

## 回滚

```sh
systemctl --user disable --now personal-team-orca.service
systemctl --user is-active personal-team-orca.service  # 预期 inactive
```

保留独立数据与版本目录，原 PMO 和飞书无需变更。若仅撤销停用，执行 `systemctl --user enable --now personal-team-orca.service` 后复查。若卸载，在停用后只移走本次新建的单元并执行 `systemctl --user daemon-reload`；不要删除原服务或未审阅的状态。升级前保留旧版程序和匹配的 profile 备份，不能假设新版写入的数据支持降级。
