# 独立 Linux PMO

用户级 systemd + 私有 Unix 套接字，不依赖 Mac、Orca 或入站端口。要求 Python 3.10+ 和独占的 Unix 账号；同一 Unix 用户可访问套接字和私有文件。

可选接入[隔离的常驻 Orca 账本](../orca/linux/README.md)。它不消费飞书消息；普通对话不依赖账本。

| 能力 | 可用范围 |
|---|---|
| 角色和对话 | 复用八角色和点名。受保护模式可独立起草、复核和修订，不启动原生 worker；终端仍可离线预览。 |
| 简报、知识、记忆 | 原只读快照不进模型。另有本人确认、按范围参考的长期条目。无日历、云文档或聊天历史读取授权。 |
| 模型 | PiCode 默认关闭。可单独开启受限公开问答；本人授权并核验受保护网关后才支持自由工作问答。 |
| 飞书 | 第二个可选服务。官方长连接，只回复新应用中本人的私聊文本，未授权时保持禁用。 |

## 本人隔离工作区

只处理本人直接私聊中的显式项目请求。普通问答、记忆、跟踪、转述和模型回复不触发操作。作用域仅限这一条：`工作区：…` 指默认副本，`项目 demo：…` 指已登记的别名，也能说「请在工作区…」「请在项目 demo 里…」。别名不能是宿主路径。

- **按目标协作**：请在工作区做一个最小 Python 加法示例，在 src 下创建加法模块，在 tests 下创建 unittest 用例，只写这两个文件，并运行测试。模型直接检索和读取已登记的副本，给出逐文件候选。查看 Git 差异后，5 分钟内按回复发 `工作区：确认应用 八位编号`，命名项目则发 `项目 demo：确认应用 八位编号`。重新核对原内容、检查和差异后才整树原子交换。一个会话仅保留一份内存候选；新编辑或项目分析、清除上下文、换题、重启和过期均会清除。确认不匹配、内容变化或不支持原子交换时不写入。差异超长会截断，不清楚变更范围时请拆小任务。
- **指定文件**：`工作区：创建 src/calc.py，定义 add(a, b) 返回两数之和`、`工作区：修改 src/calc.py，为 add 增加类型注解并运行测试`。清楚点名单文件的直接写指令保留原行为，核验后立即写入；多文件或开放目标先出候选。单文件模式不提供其他文件给模型。
- **查验**：`工作区：列出文件`、`工作区：搜索 def add`、`工作区：读取 src/calc.py`、`工作区：构建`、`工作区：运行测试`、`工作区：查看 Git 状态`、`工作区：查看 Git diff` 在本地处理。Git 对比导入基线，不连接原仓。可发 `进度`；`本话题让工程师用 M` 指定获准型号，`切回自动` 恢复默认。测试只在明确要求时执行；建议把「并运行测试」放在任务末尾。

### 开通与导入

需要专用单写入者账号、0700 状态目录、已核准的受保护模型、内存临时目录、非特权用户命名空间、Bubblewrap、libseccomp、系统 Python、Git 和支持 renameat2 的本地文件系统。当前 Linux 适配器要求合并 usr 布局和 lib64。JS/TS 使用部署中已核验的 Node（需支持权限模式和对应语法）。在应用根目录以服务账号执行：

```sh
PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_tools --synthetic
PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_project --synthetic
# 以下仅限尚未创建默认副本时使用
python3 -B -s -m adapters.linux.workspace init default
```

两项探针都真实调用获准型号，数据在临时目录，拦截 SDK 回复，不启动监听器。项目探针只复制仓库内的通用计算执行器及协作核心，附合成配置和嵌套测试，核验缺陷复现、跨文件修改、确认前未写、确认后测试和差异、重复确认、拒绝覆盖及无关文件不变。

**登记另一个项目**需要本人指定项目和审过的文件范围。在私有终端将一个 UTF-8 JSON 对象从标准输入交给 `enroll`，键为相对路径，值为完整文本；不能从聊天导入。以下是可直接运行的合成例子：

```sh
python3 -B -s -m adapters.linux.workspace enroll demo <<'JSON'
{"src/calc.py":"def add(a,b): return a-b\n","tests/unit/test_add.py":"import unittest, calc\nclass Example(unittest.TestCase):\n    def test_add(self): self.assertEqual(calc.add(3,4),7)\n","config/example.json":"{\"operation\":\"add\"}\n"}
JSON
```

随后发「请在项目 demo 里找出加法错误，修复实现并运行测试」。已有别名拒绝覆盖。真实项目只允许由操作者显式选择可供受保护模型读取和本人私聊查看的文件，使用私有管道输入，禁止复制整份 checkout、.git、密钥、私有数据、服务配置、链接、依赖和构建目录。敏感模式筛查不能代替人工审查。工作副本和基线存放在 `.local/workspaces/别名/files` 和同级 `base`，不接原仓反向同步，不写聊天内容。前一版已登记的副本应先复查是否允许跨文件读取。

别名为小写字母开头的 1–31 位小写字母、数字、下划线或短横线。支持最多 7 层目录、128 个文件、文件加目录最多 192 项、单文件 64 KiB、合计 1 MiB，导入 JSON 上限 2 MiB。每次候选最多 6 个文件。仅支持常用英文文件名和 [白名单后缀](../../core/operations.py)，包括 Python、JS/TS、Java、Go、Rust、C/C++、SQL、HTML/CSS、JSON、TOML、INI、YAML、XML、Markdown 等。文件可编辑不等于有对应编译器。

### 执行边界与撤回

- 本实现使用官方 PiCode 默认权限、严格指定的 stdio MCP 和获准模型，不开放原生 Shell 或内置文件工具。项目工具仅挂载已审副本与固定的临时提案位置，无宿主凭据、配置、额外网络或其他用户目录。普通问答继续禁用工具。单文件最多 5 轮/70 秒，项目最多 16 轮/100 秒；校验实际工具事件，未成功不回退。
- 原生 CLI 的工具、Skill、Task 参数不保证能在无凭据的隔离环境完成推理；原生 Bash 沙箱只读挂载宿主根也不符合本部署要求。未启用额外 Skill、原生 Task、第三方 MCP、发布、删除、联网、依赖安装或任意构建脚本。项目选择和新工具授权是两件事。
- 「构建」指递归编译检查 Python、解析 JSON、Node --check 检查 JS/TS（不做类型检查、不执行项目脚本）。「运行测试」另在只读隔离环境中发现嵌套的 test*.py，支持根目录和 src 导入。限制网络、系统调用、内存、CPU 和时间；不回传原始日志。无有效用例不算通过。合成测试和项目自带测试都不代替代码审查。
- 回滚时停唯一入口，按核验过的版本清单还原旧代码并重启原入口，复查连接。保留工作区、记忆和去重库。旧版不支持的多级项目将不可用，不能将其扁平化覆盖或删除。

## 本人私聊怎么用

- **查选型**：问「有哪些模型可用？」「各角色分别用什么模型」「监督员用的是什么模型？」。答案来自当前授权，只有一个时明确说明；聊天不能注册新型号。以下用 M 代表复制的完整型号，不能直接输入 M。
- **指定**：发 `切换到架构师` 或 `@架构师` 固定当前话题主角色；`这次让研究员用 M：列出验证依据` 仅改变本轮起草和修订，下一轮恢复原选择。`本话题让监督员用 M` 设置该角色被调用时的型号，不会自行触发复核。`监督员切回自动` 只撤销该角色配置。`切回自动`、`换题`、`清除上下文`、空闲 30 分钟或重启清除话题选择。不要依赖隐式换题隔离。
- **进度**：长任务（明确协作、规则匹配复核或跟踪前缀）先确认排队。其他受保护生成仍在处理时约 4 秒后确认，最多一次，不额外申请消息编辑权限。私聊 `进度`、`现在进度如何？` 或 `还在线吗？` 不排在模型后面；独立接收线程只做去重、应答和入队，不改会话。显示进程内最近一次生成的阶段、角色、型号、耗时及最近活动；自动选角未返回前不猜角色。等待完整响应不代表模型仍有心跳。长任务末尾附简短阶段回执；模型返回、复核、外部执行、平台送达是不同事实。
- **边界**：自动确认与最终答复用不同幂等键。消息发送或本地存储本身阻塞时查询仍可能延迟。不记录进度正文、推理或提示词，不推测百分比。近期状态在 30 分钟后不再显示，重启即清空。只有显式跟踪可按编号跨重启核对，不自动重放未完成的请求。
- **协作**：发 `@助理 @监督员 排期共 7 项，每项 13 分钟，检查总时长`，第一个角色起草，第二个复核。也可发 `协作：起草一份读书会流程并检查时间冲突`。对比方案、权衡风险或要求交叉检查等会按文字规则触发复核，非语义保证。普通问答只调用一次，`单次：对比两种方案` 可显式跳过自动复核。单独点名仍可固定角色。
- **长期记忆**：发 `请记住，我写周报时喜欢先写结论`，核对候选，5 分钟内复制完整的 `确认保存 …`，或发 `取消保存`。再发 `起草周报` 可按范围参考。用 `查看长期记忆`、`我的周报偏好是什么？`、`把周报偏好改为先写风险`（需再次确认）、`忘记周报偏好`（精确匹配直接删除）。还可以说 `记住：评审经验是先查边界`、`记住：晨会决定为每人发言五分钟`。不指定范围的“我喜欢…”归到“回答”，仅在提到该范围时使用。
- **边界**：`不要参考记忆，帮我写周报` 清除当前摘要并跳过本轮召回。新条目只在受保护模式接受确认，公开问答不召回。记忆操作在本地处理，不得放进跟踪任务。仅保存 2–20 字的范围、类型和 1–80 字的明确事实，不存整条消息。相同范围和类型只保留一条，最多 50 条。格式不明请按提示重述，不要提交凭据、他人信息或原始对话。规则拦截不等同于能识别所有秘密。

- **显式跟踪（需部署者启用）**：私聊发送 `跟踪任务：模拟排期，7 项每项 13 分钟，共多少分钟？只答数字`，应看到 91 和一个 T 开头的随机编号。直接复制回复末尾的 `任务状态 T…` 整行查询。编号不是授权凭据，仍须通过同一应用和本人私聊校验。
- 只认开头的完整命令和冒号。普通提问、草稿、菜单、查资料和查状态不建任务。显式任务只沿用角色和本话题选型，不读取或覆盖普通对话的草稿。完成仅表示受保护的模型返回了通过格式检查的文字且状态已读回，不保证答案正确、飞书送达或执行了外部操作。模型超时或中断记失败；账本异常显示待核对，不要重发原任务，稍后按编号查询。

- `菜单`、`模型`、`角色`：直接查看本地配置，不调用模型。只列经部署者核准的 PiCode 型号，不自动回退。点名 `@Claude`、`@Codex`、`@TraeX` 会提示未接入。
- **已获准的受保护模式**：直接问「有哪些角色，能用哪个型号？」→「我时间不多，谁适合帮我准备评审？」→「列出三个准备动作」→「写成一句群里能用的话」。开放式问题由选定模型结合当前配置、真实角色表和任务摘要回答。自动模式按目标选视角，`@研究员` 可固定视角，`切回自动` 恢复自动选择。模型不能发群消息、访问文件、修改任务或派单。要求发群只提供草稿。聊天回包和模型建议都不是外部操作回执。请勿提供凭据、超出授权范围的资料或他人隐私。
- **连续修订**：可以追加限制、纠正时间和修改当前草稿。受保护模式仅在进程内保留一个任务的角色、目标（最多 300 字）、有效约束和决定（各 600 字）、当前草稿（最多 3000 字），下一问随摘要提交给同一网关，不保存逐轮聊天记录。空闲 30 分钟、`清除上下文`、`换题`、显式换角色、查本地摘要、更换模型或服务重启会清除。用 `换个话题：…` 强制隔离；自然换题与纠正由模型判断。菜单查询不覆盖工作草稿。
- **仅启用公开模式**：`你好`、`42+17=?`、`为什么天空是蓝色的？`、`帮我制定一个三天的学习计划`：匹配有限的公开问法时直接调用模型。不会把任意私聊原文自动转给模型。其他问题请先去除非公开内容，再明确用 `公开问 如何组织一次读书会？` 授权这一条。仅限单行、最多 600 字；已知的凭据、链接、命令、敏感资料特征会被拦截。检查不能识别所有隐私，请勿提供内部资料。未匹配时只给操作提示。
- `@PMO 公开问 如何组织一次读书会？`：角色会影响模型回答。也可以单发 `@研究员`，再提问。助理整理文字，PMO 拆分交付，架构师比较方案，工程师说明实现思路，研究员列证据，测试员列边界，监督员核验条件，知识官提炼方法。均为文字职责视角，不代表独立复核、联网查证或实际执行。受保护模式可讨论实现思路，隔离项目另走上面的直接指令。
- `再简短一点`、`公开追问 请把上面的建议压缩成三条`：仅公开模式沿用两轮、五分钟的追问限制，回答每轮最多保留前 600 字；开放式能力查询在此模式由本地回答。两种模式均不读取既有聊天历史。
- `工作简报`、`知识 关键词`、`记忆`：只查离线快照，结果不进入问答上下文。也能问「我的工作简报有哪些？」「帮我查一下本地知识库里关于预算的内容」「看看我的记忆」，自然查询最多显示三条节选。未经识别的本地资料引用不触发模型代查。终端的 pmo ask 仍是离线入口，其角色选择与飞书独立。

公开问答默认关闭。在服务器上确认模型授权、数据范围以及 /dev/shm 是私有临时目录可用的 tmpfs，完成下方终端合成题后，在应用目录中将已核准的**型号名**单独写入 `.local/chat-model`，勿写密钥。首次启用可运行：

```sh
cd ~/.local/share/personal-agent-team/app
(umask 077; set -C; cat .local/model-name > .local/chat-model)
PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe
```

probe 仅在 SDK 和模型都已安装后手动运行。它用合成身份、随机题和临时去重库走 SDK 回调，验证本地帮助、身份拒绝、去重和凭据拦截，真实调用模型，拦截最终回复，不连接真实机器人、不读历史、不发测试消息。只有通过后再启用新监听。需要更换型号时，先在终端修改 .local/model-name 并通过 model-check，再由本人更新 .local/chat-model，重新跑 probe；失败时恢复原型号。移走 .local/chat-model 即停用之后的模型调用，离线能力保留。

问答使用独立的内存临时目录、标准输入和受信任的角色配置，关闭工具、MCP、插件和自动回退，不复用项目会话。40 秒超时即停止调用，不自动重试。模型生成与飞书接受回复分别记账；`python3 -m adapters.linux.feishu receipts` 仅输出汇总：generated 为生成、local 为本地、timeout/unavailable 为模型失败提示，accepted 为平台接受、failed 为发送未确认。平台接受不代表用户已读。去重和回执不存正文。

## 可选：批准本人工作问答

仅由部署者在本人明确授权、确认组织的服务和数据处理范围后启用。不能根据模型名、账号、网络位置或模型自述推定网关安全。在同级候选目录检查官方 CLI 来源与版本，在隔离环境中用合成题核对实际推理请求的协议、主机和端口与批准的内部网关完全一致，排除直连、重定向、回退和额外的正文外发。只比较目的地，不抓取或记录请求正文、鉴权头、地址或密钥。网关下游留存和访问策略需由组织另行确认。

配置文件为候选目录的 `.local/protected-chat.json`，仅本人可读写（0600），不提交。字段：

- `model`：与 `.local/chat-model` 完全相同的型号。
- `cli`：在已核验安装中用 `python3 -B -c 'from adapters.linux.chat import picode_digest; print(picode_digest())'` 获取的入口及主程序摘要。
- `origin`：批准的推理网关的 Node URL.origin（包括协议及非默认端口）的 SHA-256 小写十六进制值。
- `bootstrap`：唯一允许的固定、无查询参数、无正文的初始化 GET 请求 URL.href 的同类摘要。不可包含身份凭据。不需要例外时填 64 个零。

先运行 `PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe --dialogue`。它会发起多次真实模型调用，检查随机排期与省略前提的追问、角色和型号、首轮限制、后续改期、草稿压缩、换题和重置；只拦截合成回复，不对外发送。逐项通过后再发布。每次查询检查型号和程序摘要；已存在授权但校验失败时停用模型。网关限制针对核验过的使用 Node fetch 的 CLI 构建，拒绝其他目的地及重定向，不是操作系统级网络隔离。更换构建、依赖或网关须重新审核。无法核验时不允许启用。要完全停用问答，先移走 `.local/chat-model`；存在任一受保护策略但基础授权失效时，不走公开模式。

## 首次部署

在可信开发机上从审查过的提交打包。只转移白名单包，不复制工作区、.git、.local、账号或凭据，不在服务器登录 GitHub。

```sh
git archive -o team.tar HEAD team.py core/roles.json core/协作约定.md core/collaboration.py core/memory.py core/routing.py core/activity.py core/operations.py adapters/routes.json adapters/offline.py \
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
python3 -m unittest adapters.linux.test_pmo adapters.linux.test_chat adapters.linux.test_tracking adapters.linux.test_team adapters.linux.test_progress adapters.linux.test_tools adapters.linux.test_project -v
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

## 协作和长期记忆的验收

[可替换的核心接口与离线执行器](../../core/README.md)不选供应商。线上适配器在单一工作线程内串行生成，同一受保护通道、每阶段独立的内存目录和进程，不共享会话、不调用工具或外部回退。一次任务最多三次调用，单次 40 秒，总预算 85 秒。复核只接收本轮要求和初稿；必要时将复核意见交给新进程修订。没有第二次复核时明确标注。角色不同不代表异构模型、原生子代理或真实项目执行。必要上下文不足时请在本轮写明验收条件。超时、不可核实或格式错误时不会把草稿作为成功回执；阶段耗时与状态只在内存中，跟踪账本仍不存正文。

在审核过的候选目录运行 `PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_team --synthetic`。会用已批准模型真实起草一道算术题，先验证初稿正确，再人为引入一处错误，要求独立复核和修订；另一次真实调用检验只取匹配范围。使用独立临时记忆、合成身份和官方 SDK 回调，拦截最终发送。另测错误身份、重复事件、模拟复核超时、跨进程打开、修改、遗忘与迁移。测试不访问本人记忆或生产任务表，不代表实际平台送达。

## 仅限本人私有环境的迁移

长期条目位于应用私有目录 `.local/memory/confirmed.json`，与旧快照、角色选择和跟踪库分开。按问题中明确出现的范围匹配，较长优先，最多两条作为参考数据传给已核验的受保护模型。范围切换、改错、删除或清除会清空关联短时上下文；清除上下文本身不会删除长期条目。没有后台挖掘或自动导入，重启不恢复未确认候选。授权范围和可见性由部署者核对，程序不根据网络名称猜测授权。

1. 仅在两个均获授权、本人独占的内网环境操作。两边先停本人入口，避免写入并发。在应用根目录运行 `umask 077`，确认 `.local/memory` 为本人所有、权限 0700。源端执行 `python3 -B -s -m adapters.linux.preferences export`，只生成同目录 `transfer.json`（0600），目标已存在则拒绝。它是明文，不打印、不放进聊天、仓库或公共同步目录。
2. 本人通过已授权的私有传输方式仅把这一份文件置于目标的同名私有目录。工具自身不联网、不传凭据。目标先确认没有 `confirmed.json`，再执行 `python3 -B -s -m adapters.linux.preferences import`，执行与保存同样的校验，拒绝链接、权限异常和覆盖，成功后移除目标中转文件。原快照不会被导入。
3. 复核后移除源端中转文件，再按原授权启动唯一入口。换设备须重新核验通道和本人身份。修改和遗忘会使本地中转副本失效；已迁出的副本、备份或平台原消息不会自动清除，须在对应位置另行处理。切勿把整个私有目录复制到新环境。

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
PYTHONPATH="$base/sdk" python3 -s -m unittest adapters.linux.test_pmo adapters.linux.test_chat adapters.linux.test_tracking adapters.linux.test_team adapters.linux.test_progress adapters.linux.test_tools adapters.linux.test_project -v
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

## 可选：显式任务跟踪

先安装[常驻 Orca](../orca/linux/README.md)，并单独完成受保护问答认证。只使用专用、无配对的 profile；在其中注册唯一用于记账的文件夹工作区 `/profile/team`，不用真实项目。没有该目录和工作区时才做以下首次登记，已有部署跳过：

```sh
cd ~/.local/share/personal-agent-team/app
mkdir -m 700 ~/.local/share/personal-team-orca/profile/team
python3 -B -s -c 'from adapters.linux.ledger import _cli; _cli("repo","add","--kind","folder","--path","/profile/team")'
```

在应用目录执行一次初始化。不要同时启动第二个飞书监听器。下方合成验收会真实调用一次批准模型，在常驻 Run 留下三条匿名记录；仅当工作区空闲时运行，勿与真实任务并行。合成身份、事件和去重库均独立，不使用真实聊天，SDK 回复和 Python 网络连接已拦截。

```sh
umask 077
cd ~/.local/share/personal-agent-team/app
python3 -B -s -m adapters.linux.tracking --init
PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_tracking --synthetic
systemctl --user restart personal-team-feishu.service
systemctl --user is-active personal-team-pmo personal-team-feishu personal-team-orca
```

- 飞书先校验应用、本人、私聊和时效，再按原有事件与消息散列去重。只在通过本地检查、即将生成文字时写入本人专用的 `.local/tracking.sqlite`，三列为随机编号、更新时间、状态。未启用、权限过宽或无法写入时拒绝跟踪，不走公开问答。普通聊天不访问账本。
- 本地先记 running，生成后写待核对状态。外部 PMO 通过隔离的官方 CLI 检索固定 Run，按编号先查后建，编号中的 UUID 同时作为创建请求幂等键。Orca 的 spec、标题和显示名仅为编号，不传 result、备注、正文、用户或消息标识。Orca 自身管理内部 Run、终端、任务 ID 和时间。无自动过期；按编号只能查询状态，不能恢复文本。
- 写入后重新核对唯一记录、空结果和目标状态。查询已确认的编号也须再次读回；数据冲突、断连、回执丢失均不报成功。后台约每 30 秒对账，服务启动将未完成生成标成中断，绝不重放模型或重发消息。启动时或首次写入恢复专用协调终端，只运行固定等待程序；拒绝绑定其他在线终端或不唯一的 Run。状态查询和对账不触发第二次生成。
- 验收包含非本人拒绝、重复投递、普通草稿不登记、随机算术、模拟模型超时、真实创建后模拟丢回执、重新打开本地库和常驻读回。连接存在不能证明客户端送达。回滚时先停唯一飞书单元，还原旧版 `feishu.py`、`chat.py`，移走新版专用的 `tracking.py`、`ledger.py`、`probe_tracking.py`、`test_tracking.py`，重启原单元。保留去重库、跟踪库、原配置和专用 Run；回滚期间不再对账。

## 迁移复用边界

通用运行副本的角色、协作约定、四个 team 技能和空白模板直接复用，无需搬运宿主目录。入口沿用 `team.mentions`；需要预先固定执行视角时使用 `team.route` 的角色结果，不采用桌面引擎表授予执行能力。共享层 [routing](../../core/routing.py) 负责点名协作、选型与阶段映射，[activity](../../core/activity.py) 只接收阶段元数据；执行调度、任务回执、记忆仍用原有核心。桌面 team-router 是对宿主的指引，不是持续会话或自动重启程序；桌面原生工作者、项目读写、技能授权、历史会话不会随模板迁移。服务重启由用户服务管理器负责，任务对账由原跟踪器负责。

候选目录运行 `PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_progress --synthetic`：合成事件经过唯一入口同款调度器，在真实受保护调用尚未结束时查进度与在线，拦截确认和最终答复。测试耗时不含平台链路。双型号分配、超时和并发拒绝由 test_progress 使用合成执行器验证，不能由此声称第二个型号已开通。

## 在原受保护通道添加第二型号

1. 分清三件事：CLI 目录中的选项、本人当前账号在同一提供方的授权、入口实际允许的型号。经核验的版本可在同一隔离和出口限制下运行 `picode aa-managed --model-catalog` 获取选择名。不要输出整个目录、配置或认证响应。若当前版本不支持，或不能单独核实该账号和数据范围，停止添加。目录可列、模型自述、共享提供方名称都不能单独作为授权。
2. 仅对已明确许可的候选，用相同受保护配置、禁工具、`--fallback off` 和合成题核验。CLI 选择名与网关收到的型号可能不同。核对初始化事件的选择名和目标通道、实际 POST 的 model 字段，不能保存或展示请求、凭据和地址。若任一不可确认，停止。当前实现仅支持已经核验过的 JSON POST 协议。
3. 受保护入口继续读取 `.local/chat-model` 和 `.local/protected-chat.json` 作为默认型号及通道。终端 model-check 的 `.local/model-name` 不会添加问答选项。可在独立候选应用的 `.local/protected-models.json` 添加一份仅本人可读写的清单（0600），示意如下，不能原样启用：

```json
{"approval":"<基础 protected-chat.json 原始字节的 SHA-256 十六进制摘要>","models":{"Review-2.1-Local":"sample/review-2.1"}}
```

默认型号须为同前缀的实际 ID，例如 `sample/first`。清单只绑原审批和至多八个已核准的选择名及实际 ID，没有 URL、密钥或新提供方。程序重验原 CLI 摘要和网关，额外清单失效、请求型号偏移或回包不符均不自动代换。可用 `这次用 Review-2.1-Local：验算 7×13`、`本话题让监督员用 Review 2.1`、`@助理 @监督员 7 项各 13 分钟，共几分钟？`、`切回自动`。无歧义时也接受实际 ID 或其末段，不注册新型号。

4. 恰好两个已批准型号时，在候选目录运行 `PYTHONPATH=../sdk python3 -B -s -m adapters.linux.probe_progress --synthetic --dual`。会真实调用默认型号起草、第二型号复核，随后单次指定第二型号再恢复默认。探针用独立临时状态和合成 SDK 事件，验证去重、隔离、实际选择、在线查询及算术正确性，拦截全部回复。无参数开关时仅检查默认型号。上线前备份对应版本和文件摘要；只重启原有入口。撤回时停该入口，核验并移走新增清单，恢复 chat、gateway.cjs、dialogue、capabilities、probe_progress、test_chat、test_progress 及 core/routing.py，启动原入口。保留原基础审批、记忆、跟踪和去重库。

## 更新与回滚

进度升级先保留 chat、cooperate、tracking、dialogue、capabilities、feishu 六个旧模块及新旧摘要。回滚时停唯一飞书单元，核对摘要后还原六个模块，移走新增的 core/routing.py、core/activity.py 和 adapters/linux 下的 test_progress.py、probe_progress.py，再启动原单元。核验三服务、SDK 连接和原有去重。不要还原旧数据库或复制私有文件。之前的独立版本按下述范围撤回。

上一版协作升级涉及 `adapters/linux/` 下的 chat、capabilities、dialogue、tracking、probe_tracking 五个原有程序。上线前在私有回滚目录保留这些文件和新旧摘要。撤回时停唯一飞书入口，核对文件摘要，恢复五个旧文件；移走本次新增的 cooperate、preferences、probe_team、test_team 及 `adapters/offline.py`、`core/collaboration.py`、`core/memory.py`。保留私有记忆和去重、跟踪库，旧程序忽略新增长期条目。只启动原入口，核验三服务、连接与离线命令。需要恢复协作时重新部署整套匹配版本，勿混用模块。

更新前备份 adapters/linux/ 下受审查的旧版程序和说明，单独保留私有状态和 unit。先在同级候选目录运行测试与合成 probe，再原子替换文件，只重启 personal-team-feishu.service。异常时停止该单元，核对更新前后文件摘要，恢复旧版程序及原有配置，移走本次新增的授权文件和新版专用模块，再启动该单元。若旧版已有 .local/chat-model 则保留。旧版忽略新增的 receipt 表，不删 seen.sqlite，以免重复处理。不要把任何私有目录复制到代码包。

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
