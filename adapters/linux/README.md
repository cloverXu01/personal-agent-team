# 独立 Linux PMO

用户级 systemd + 私有 Unix 套接字，不依赖 Mac、Orca 或入站端口。要求 Python 3.10+ 和独占的 Unix 账号；同一 Unix 用户可访问套接字和私有文件。

| 能力 | 可用范围 |
|---|---|
| 角色和对话 | 复用 team.py 的八角色、点名与难度限制。只保存角色和工具选择，单个本人会话与本地 CLI 共用。无跨轮语义或自动派单。 |
| 简报、知识、记忆 | 仅查询本人审核的本地快照，缺资料时明确提示。无日历、云文档、任务或聊天历史授权。 |
| 模型 | 服务不向模型传递消息或快照。普通对话返回路由预览。终端可单独验证合成题；登录工具不会开启聊天转发。 |
| 飞书 | 第二个可选服务。官方长连接，只回复新应用中本人的私聊文本，未授权时保持禁用。 |

## 首次部署

在可信开发机上从审查过的提交打包。只转移白名单包，不复制工作区、.git、.local、账号或凭据，不在服务器登录 GitHub。

```sh
git archive -o team.tar HEAD team.py core/roles.json core/协作约定.md adapters/routes.json \
  adapters/linux skills/team-agenda/SKILL.md skills/team-delivery/SKILL.md \
  skills/team-distill/SKILL.md skills/team-evidence/SKILL.md \
  tasks/模板.md tasks/看板.md knowledge/模板.md memory/长期.md reviews/候选.md
```

服务器先检查 `loginctl show-user "$USER" -p Linger` 为 yes，`systemctl --user list-unit-files 'personal-team-*'`、`systemctl --user list-units --all 'personal-team-*'` 和下列路径无已有部署；冲突则停止。将包放在当前目录，在新 Bash 终端执行：

```bash
set -eu
umask 077
base="$HOME/.local/share/personal-agent-team"
units="$HOME/.config/systemd/user"
mkdir -p "$HOME/.local/share" "$units"
mkdir "$base"
mkdir "$base/app"
tar -xf team.tar --no-same-owner -C "$base/app"
cd "$base/app"
python3 team.py roles
python3 team.py export >/dev/null
python3 -m unittest adapters.linux.test_pmo -v
for unit in personal-team-pmo.service personal-team-feishu.service; do
  test "$(systemctl --user show "$unit" -p LoadState --value)" = not-found
  test ! -L "$units/$unit"
  (set -C; cat "adapters/linux/$unit" > "$units/$unit")
done
systemctl --user daemon-reload
systemd-analyze --user verify personal-team-pmo.service personal-team-feishu.service
systemctl --user enable --now personal-team-pmo.service
```

断开客户端，另开终端检查：

```bash
cd ~/.local/share/personal-agent-team/app
systemctl --user is-enabled personal-team-pmo.service
systemctl --user is-active personal-team-pmo.service
python3 -m adapters.linux.pmo ask <<<'菜单'
python3 -m adapters.linux.pmo ask <<<'@PMO 工作简报'
python3 -m adapters.linux.pmo ask <<<'切回自动'
```

可在空闲时执行 `systemctl --user restart personal-team-pmo.service`，等套接字恢复后复查已选角色。异常退出由 Restart=on-failure 恢复；检查 `systemctl --user show personal-team-pmo.service -p NRestarts`。服务重启不等于整机重启。

## 快照

本人从标准输入导入，例如 `python3 -m adapters.linux.pmo load 知识 < 已审核摘要.json`。每次替换一个栏目，先私下备份。输入为至多 50 项的 JSON 数组，每项只允许下列字段，值均为 1–200 字符非空字符串。空数组清空该栏目。文件分别为 .local/{tasks,knowledge,memory}/approved.json；不导入原始资料、秘密或他人隐私。

- 工作简报：日期、事项、负责人、截止、状态、下一步、来源。
- 知识：标题、结论、依据、边界、日期。
- 记忆：范围、偏好、依据、复查。仅迁移用户确认且仍有效的偏好。

## 可选模型验证

从官方渠道校验并解包 Linux Node.js（>=20.18）到 `$base/node`。取官方 PiCode 安装指南或更新器指向的发行包，用该 Node 的 npm 在空目录中以 `--global --prefix "$base/picode" --ignore-scripts` 和单独缓存安装，勿凭同名包猜测来源。确认 node/bin/node、picode/bin/picode 存在。本人在私有终端单独授权，配置目录为应用同级的 picode-state。在 app/.local/model-name 写入一行获准的模型名，不写密钥。

```sh
cd ~/.local/share/personal-agent-team/app
python3 -m adapters.linux.setup model-setup
python3 -m adapters.linux.setup model-check
```

检查只用助理和固定算术题，固定模型、关闭回退和工具；非零退出、答案不符、超时均不通过。不代表其他引擎或任意聊天可用。

## 独立飞书机器人

可选依赖放在全新目录。网络慢时可先在可信机器下载适用于目标平台的 wheel 及依赖，核对散列后加 `--no-index --find-links 私有包目录`。

```sh
base="$HOME/.local/share/personal-agent-team"
cd "$base/app"
python3 -m pip --isolated install --ignore-installed --only-binary=:all: --target "$base/sdk" \
  lark-oapi==1.10.0 websockets==13.1
PYTHONPATH="$base/sdk" python3 -s -m unittest adapters.linux.test_pmo -v
```

确认 SDK 测试没有跳过。真实 SDK 解析合成事件，拦截回复方法，不连接飞书或发送消息。

1. 从[官方 CLI 发行页](https://github.com/larksuite/cli/releases)校验 Linux 二进制并放到 `$base/lark-cli`（0700）。本人在私有终端执行 `python3 -m adapters.linux.setup new-app`，扫描终端二维码，明确选择**新建应用**。官方 CLI 使用专用 registration 目录，只配置 CLI，不替 SDK 配对。若模板要求超出下述权限、无法新建或扫码，改用[开发者后台](https://open.feishu.cn/app)手动新建企业自建应用。二选一，勿重复新建或选择已有应用。不要转发授权链接、二维码或凭据。
2. 启用机器人，应用可用范围仅本人。应用权限：单聊消息读取 `im:message.p2p_msg:readonly`、以应用身份发送消息 `im:message:send_as_bot`。不申请群聊、通讯录或云文档权限。在开放平台 API 调试台**切换到该新应用**，用人员选择器查本人在该应用下的 open_id，无法核实则停止。不能复用其他应用的 open_id 或 union_id，不能由第一条消息决定本人身份。
3. 在服务器私有终端运行下方命令。setup 隐藏输入新应用 App ID、App Secret 和本人 open_id，文件仅本人可读，拒绝覆盖。不要用命令参数或聊天传密钥。长连接需要先启动，平台才能检测监听端。
4. 在新应用后台选“使用长连接接收事件”，仅订阅 `im.message.receive_v1`，由本人按组织流程确认版本、授权和发布范围。未获批或未连接不能宣称收发成功。

```sh
cd ~/.local/share/personal-agent-team/app
python3 -m adapters.linux.feishu setup
systemctl --user enable --now personal-team-feishu.service
systemctl --user is-active personal-team-feishu.service
```

10 分钟外和超前超过 60 秒的消息丢弃；仅存事件与消息标识的散列，随新消息清理一天前记录。队列有界，发送前占位，超时、溢出或进程退出可能丢回复，不自动重发。处理失败留下 .local/delivery-failed 标记。进程 active 不等于平台连通。两个服务均禁用 stdout/stderr 和 core dump。轮换时先停监听，在平台撤销旧密钥，由本人移走旧配置后再 setup。

## 回滚

只移除确认由本次安装创建的单元。先停入口，再停 PMO：

```sh
systemctl --user disable --now personal-team-feishu.service
systemctl --user disable --now personal-team-pmo.service
units="$HOME/.config/systemd/user"
rm -- "$units/personal-team-feishu.service" "$units/personal-team-pmo.service"
systemctl --user daemon-reload
```

在新应用后台撤销授权。按需保留审核过的摘要；独立目录可能含注册信息、模型认证和去重状态，勿整目录上传或提交。回退版本时先停服务，仅还原已审查的程序和配套依赖，保留私有状态并重新验收。
