# 独立 Linux PMO

用户级 systemd + 私有 Unix 套接字，不依赖 Mac、Orca 或入站端口。要求 Python 3.10+ 和独占的 Unix 账号；同一 Unix 用户可访问套接字和私有文件。

| 能力 | 可用范围 |
|---|---|
| 角色和对话 | 复用八角色和点名。飞书公开问答只用短时内存，不派单；终端仍可离线预览。 |
| 简报、知识、记忆 | 仅查询本人审核的本地快照，缺资料时明确提示。无日历、云文档、任务或聊天历史授权。 |
| 模型 | 可选的 PiCode 公开问答。需单独启用；不发送本地快照、历史聊天或整段未分类的私聊。 |
| 飞书 | 第二个可选服务。官方长连接，只回复新应用中本人的私聊文本，未授权时保持禁用。 |

## 本人私聊怎么用

- `菜单`、`模型`：看当前角色与模型。只支持一个经部署者授权的 PiCode 型号，不自动回退。点名 `@Claude`、`@Codex` 或 `@TraeX` 会明确提示未接入。换角色不会更换模型。
- `你好`、`42+17=?`、`为什么天空是蓝色的？`、`帮我制定一个三天的学习计划`：匹配有限的公开问法时直接调用模型。不会把任意私聊原文自动转给模型。其他问题请先去除非公开内容，再明确用 `公开问 如何组织一次读书会？` 授权这一条。仅限单行、最多 600 字；已知的凭据、链接、命令、敏感资料特征会被拦截。检查不能识别所有隐私，请勿提供内部资料。未匹配时只给操作提示。
- `@PMO 公开问 如何组织一次读书会？`：角色会影响模型回答。也可以单发 `@研究员`，再提问。助理整理文字，PMO 拆分交付，架构师比较方案，工程师说明实现思路，研究员列证据，测试员列边界，监督员核验条件，知识官提炼方法。均为同一模型的文本视角，不代表独立复核、联网查证或实际执行。代码任务仍需独立开发引擎。
- `再简短一点`、`公开追问 请把上面的建议压缩成三条`：仅此类追问带上最近两轮公开问答，每轮最多保留回答前 600 字、五分钟。新问题开新话题。切换角色、查询本地资料、`清除上下文` 或服务重启会清掉前文；`切回自动` 还会恢复默认助理。不会读取既有聊天历史。
- `工作简报`、`知识 关键词`、`记忆`：只查离线快照，结果不进入问答上下文。终端的 pmo ask 仍是离线入口，其角色选择与飞书独立。

公开问答默认关闭。在服务器上确认模型授权、数据范围以及 /dev/shm 是私有临时目录可用的 tmpfs，完成下方终端合成题后，在应用目录中将已核准的**型号名**单独写入 `.local/chat-model`，勿写密钥。首次启用可运行：

```sh
cd ~/.local/share/personal-agent-team/app
(umask 077; set -C; cat .local/model-name > .local/chat-model)
PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe
```

probe 仅在 SDK 和模型都已安装后手动运行。它用合成身份、随机题和临时去重库走 SDK 回调，真实调用模型，拦截最终回复，不连接真实机器人、不读历史、不发测试消息。只有通过后再启用新监听。需要更换型号时，先在终端修改 .local/model-name 并通过 model-check，再由本人更新 .local/chat-model，重新跑 probe；失败时恢复原型号。移走 .local/chat-model 即停用之后的模型调用，离线能力保留。

问答使用独立的内存临时目录、标准输入和固定角色系统指令，关闭工具、MCP、插件和自动回退，不复用项目会话。40 秒超时即停止调用，不自动重试。模型生成与飞书接受回复分别记账；`python3 -m adapters.linux.feishu receipts` 仅输出汇总：generated 为生成、local 为本地、timeout/unavailable 为模型失败提示，accepted 为平台接受、failed 为发送未确认。平台接受不代表用户已读。去重和回执不存正文。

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
python3 -m unittest adapters.linux.test_pmo adapters.linux.test_chat -v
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
PYTHONPATH="$base/sdk" python3 -s -m unittest adapters.linux.test_pmo adapters.linux.test_chat -v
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

10 分钟外和超前超过 60 秒的消息丢弃；仅存事件与消息标识的散列、接收时间及结果类别，随新消息清理一天前记录。队列有界，发送前占位，超时、溢出或进程退出可能丢回复，不自动重发。处理失败留下 .local/delivery-failed 标记。进程 active 不等于平台连通。两个服务均禁用 stdout/stderr 和 core dump。轮换时先停监听，在平台撤销旧密钥，由本人移走旧配置后再 setup。

## 更新与回滚

更新前备份 adapters/linux/ 下受审查的旧版程序和说明，单独保留私有状态和 unit。先在同级候选目录运行测试与合成 probe，再原子替换文件，只重启 personal-team-feishu.service。异常时停止该单元，恢复旧版程序，移走新增的 .local/chat-model 和新版专用模块，再启动该单元。旧版忽略新增的 receipt 表，不删 seen.sqlite，以免重复处理。不要把任何私有目录复制到代码包。

## 完整卸载

只移除确认由本次安装创建的单元。先停入口，再停 PMO：

```sh
systemctl --user disable --now personal-team-feishu.service
systemctl --user disable --now personal-team-pmo.service
units="$HOME/.config/systemd/user"
rm -- "$units/personal-team-feishu.service" "$units/personal-team-pmo.service"
systemctl --user daemon-reload
```

在新应用后台撤销授权。按需保留审核过的摘要；独立目录可能含注册信息、模型认证和去重状态，勿整目录上传或提交。回退版本时先停服务，仅还原已审查的程序和配套依赖，保留私有状态并重新验收。
