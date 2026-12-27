# 个人 PMO 接入与迁移

## 入口
在 Orca 的个人 PMO **新对话**中发“菜单”。点名为文字前缀，不要求添加独立联系人。可以只选角色，也可以指定引擎，例如「@Claude @研究员 比较这两段实验记录」。续问由 PMO 在同话题带入必要摘要；换话题或发“切回自动”即取消。不是持久化的各引擎原生会话。

Bot 主会话是 Codex，PiCode 通过本地命令答日常文字问题，仍有一次主会话开销。路由基于 PMO 语义判断和脚本关键词兜底。角色及默认引擎见 python3 team.py roles。项目实作与问答是不同权限的操作。工作者只接收本次需要的信息。模型服务可能联网。

## 飞书
在个人 PMO 的 Connectors 增加 Feishu (中国大陆)，本人用手机扫码确认，按需完成组织审核；Who can ask 仅本人。若出现配对提示只在该应用私聊中发送界面提供的配对文本。验证：先发“菜单”，再发“@PiCode 将‘周五验收’整理成一个待办草稿，不创建任务”，最后发“@Claude 列出一个验收反例”。必须实际收到对应回复才算接通。

[官方配对指南](https://github.com/stablyai/orca/blob/main/docs/connectors/feishu-lark-beta.md)。消息连接和本地 lark-cli 访问文档、日历、任务是不同授权。私聊接入不等于授予全部数据权限。主机和 Orca 需保持运行。

## PMO 操作
从团队目录执行，所有正文从标准输入或 UTF-8 文件读取。ask 仅作文字讨论；dispatch 要在 Orca 协调会话中指定已注册工作区，不在 Bot 主目录操作项目。下列命令先预览，执行时追加 --run。

```bash
python3 team.py ask example/练习材料.md --role supervisor
python3 team.py dispatch example/练习材料.md --role architect --worktree 'path:/替换为项目绝对路径'
```

启动回执不等于交付。记录 Run、Task 和 Dispatch ID，用以下命令收取结果（若 orca 不在 PATH，可使用应用包内 Contents/Resources/bin/orca）。

```bash
orca orchestration check --peek --json
orca orchestration worker-show --dispatch '替换为派单ID' --json
orca orchestration worker-read --dispatch '替换为派单ID' --source auto --json
```

## 在另一台设备安装
复制本目录；在 Orca 建一个新的个人 PMO，再运行 python3 adapters/orca/install.py pmo 预览。确认是新建或旧模板 Bot 后追加 --apply；目录标识按本机替换。自定义身份请手工合并，不覆盖个人内容。保留 Never 约束。

运行副本位于 Bot 主目录的 team/ 和 skills/team-*/，不要求 Orca 读取文稿目录；飞书技能链接到本机已安装的对应技能。修改仓库后重新运行安装器同步。安装器只更新清单中的文件，遇到本地修改冲突会停止。实际任务、记忆和知识卡在 Bot 的 team/.local/，需单独备份。只将复核过的通用经验带回仓库。更换工具优先修改 adapters/routes.json 和 team.py，保留 core/ 与 skills/。撤销时恢复 SOUL.before-team-v2.md 到 SOUL.md，并在保留私有记录后移走安装器管理的运行副本及本次创建的链接。
