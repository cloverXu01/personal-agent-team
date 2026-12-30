# 个人 PMO 接入与迁移

## 入口
在 Orca 的个人 PMO **新对话**中发“菜单”。点名为文字前缀，不要求添加独立联系人。可以只选角色，也可以指定引擎，例如「@Claude @研究员 比较这两段实验记录」。可用问答 ID 见 `python3 team/team.py agents`，项目 worker 见 `python3 team/team.py doctor`。续问由 PMO 在同话题带入必要摘要；换话题或发“切回自动”即取消。不是持久化的各引擎原生会话。

默认示例使用 Codex 作 Bot 主会话，PiCode 通过本地命令答日常文字问题。主会话的选择由 Orca 管理，调用另一个 CLI 时仍有主会话开销。路由基于 PMO 语义判断和脚本关键词兜底。角色及默认引擎见 python3 team.py roles。项目实作与问答是不同权限的操作。工作者只接收本次需要的信息。模型服务可能联网。

## 飞书
在个人 PMO 的 Connectors 增加 Feishu (中国大陆)，本人用手机扫码确认，按需完成组织审核；Who can ask 仅本人。若出现配对提示只在该应用私聊中发送界面提供的配对文本。验证：先发“菜单”，再发“@PiCode 将‘周五验收’整理成一个待办草稿，不创建任务”，最后发“@Claude 列出一个验收反例”。可把示例中的点名换为本机已登录的问答 Agent。实际收到回复可验证收发链路。

[官方配对指南](https://github.com/stablyai/orca/blob/main/docs/connectors/feishu-lark-beta.md)。消息连接和本地 lark-cli 访问文档、日历、任务是不同授权。私聊接入不等于授予全部数据权限。主机和 Orca 需保持运行。

## PMO 操作
从团队目录执行，所有正文从标准输入或 UTF-8 文件读取。ask 仅作文字讨论；dispatch 要在 Orca 协调会话中指定已注册工作区，不在 Bot 主目录操作项目。下列命令先预览，执行时追加 --run。

```bash
python3 team.py ask example/练习材料.md --role supervisor
python3 team.py dispatch example/练习材料.md --role architect --worktree 'path:/替换为项目绝对路径'
```

### 单次问答与回执

当前负责人能完成就直接交付。需要调用时，ask 每次只启动一个 CLI 进程，失败或超时不重试、不换引擎。PiCode 和 Claude 限一轮；这是适配器的调用预算，不保证底层只有一次网络请求，也不含主会话。内置适配器需要兼容其参数和输出格式的 CLI 版本；自定义文字命令使用标准输入和纯文本输出。脚本不会自动续接会话；用 --context 指定不超过 1200 字符的 UTF-8 摘要，超长拒绝，不参与选型。只传本轮所需内容。

```bash
python3 team.py ask example/练习材料.md --role qa --agent codex --model example-model
python3 team.py wait
python3 -B -m unittest discover -s tests -v
```

示例只预览选型、等待和运行离线测试。测试员可在 adapters/routes.json 的 qa 项选择默认引擎，也可如上临时指定；example-model 仅为占位符。--level 选任务类型；--effort 可选 low、medium、high，支持时默认 low。原生派单必须同时指定 --model 才传档位，否则由宿主决定。此适配器不为 TraeX 指定型号或档位。

ask --run 的答案走标准输出或 --out 新文件，标准错误输出一行 JSON 回执。status 为 answered、failed 或 timeout。model 和 effort 是请求值，selected_model 是初始化选择；仅 usage 中的 model 与计数来自结果元数据。没有归属的型号为 null，缺少计数或空列表表示未知。按型号明细优先于合计，input、output、cache_read、cache_write、reasoning 保留上游口径，不能直接相加。别把这份回执当成主会话或项目工作者的总账。

### 等待派单

优先用宿主通知。需要等待时，在对应协调会话运行一次 python3 team.py wait --run：只窥看未读事件，最多等 30 秒，不确认收件，不输出正文。event 表示有相关类型通知（可能来自另一派单），pending 表示本次等待到期，unknown 表示无法确认；不支持该接口时检查宿主版本，不循环调用。启动和通知都不等于交付。记录 Run、Task 和 Dispatch ID，用以下命令收取结果（若 orca 不在 PATH，可使用应用包内 Contents/Resources/bin/orca）。

```bash
orca orchestration check --peek --json
orca orchestration worker-show --dispatch '替换为派单ID' --json
orca orchestration worker-read --dispatch '替换为派单ID' --source auto --json
```

## 在另一台设备安装
复制本目录；在 Orca 建一个新的个人 PMO，再运行 python3 adapters/orca/install.py pmo 预览。确认是新建或旧模板 Bot 后追加 --apply；目录标识按本机替换。自定义身份请手工合并，不覆盖个人内容。保留 Never 约束。

运行副本位于 Bot 主目录的 team/ 和 skills/team-*/，不要求 Orca 读取文稿目录；飞书技能链接到本机已安装的对应技能。修改仓库后重新运行安装器同步。安装器只更新清单中的文件，遇到本地修改冲突会停止。实际任务、记忆和知识卡在 Bot 的 team/.local/，需单独备份。只将复核过的通用经验带回仓库。在 Bot 的 team/.local/agents.json 配置文字命令、角色默认引擎和项目派单；格式见仓库 README。Orca 已注册的 worker 也可直接用其 ID 派单。撤销时恢复 SOUL.before-team-v2.md 到 SOUL.md，并在保留私有记录后移走安装器管理的运行副本及本次创建的链接。
