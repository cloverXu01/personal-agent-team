import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch

from . import chat, feishu, pmo


class Conversation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / "chat-model").write_text("test/example")
        self.generate = Mock(return_value="合成答案")
        self.bot = chat.Conversation(self.state, self.generate)

    def test_capability_queries_are_local_and_composable(self):
        for text in ("接入了哪些 agent，可选的模型有哪些？", "有哪些智能体？分别支持哪些引擎？",
                     "目前能用啥型号，如何切换角色？", "你能做什么？", "助手列表", "你是谁",
                     "ＷＨＩＣＨ Agents & LLMs are available?", "What can you do?",
                     "目前支持什么型号，如何选择模型？", "List your supported engines", "Which model are you running?",
                     "What is my current role?", "How can I switch bots?",
                     "现在用的是哪个？", "那怎么换？", "还有哪些能用？", "What about the others?",
                     "公开问 你接入了哪些模型？", "Claude 可以用吗？"):
            with self.subTest(text=text):
                reply = self.bot.answer(text)
                for part in ("@PMO", "@助理", "PiCode", "test/example", "切回自动", "未接入"):
                    self.assertIn(part, reply)
                self.assertEqual(self.bot.outcome, "local")
                self.assertFalse(self.bot.history)
        self.generate.assert_not_called()

    def test_current_role_and_configuration(self):
        self.bot.answer("@研究员")
        self.assertIn("当前角色：研究员", self.bot.answer("我现在用的是哪个？"))
        self.assertIn("当前角色：研究员", self.bot.answer("我选了谁？"))
        self.assertIn("分解交付物", self.bot.answer("PMO 能干嘛？"))
        self.assertIn("当前角色：研究员", self.bot.answer("What are their responsibilities?"))
        self.assertIn("关键约束", self.bot.answer("各自负责什么"))
        self.bot.answer("切回自动")
        self.assertIn("自动（助理）", self.bot.answer("当前角色和引擎"))
        config = self.state / "chat-model"
        config.write_text("other/fixture")
        self.assertIn("other/fixture", self.bot.answer("那模型呢"))
        config.unlink()
        reply = self.bot.answer("有哪些角色和可用的模型")
        self.assertIn("未启用", reply)
        self.assertNotIn("other/fixture", reply)
        self.assertIn("@PMO", reply)
        self.generate.assert_not_called()

    def test_local_followups_never_resume_stale_public_history(self):
        self.bot.answer("你好")
        self.bot.answer("有哪些角色")
        self.assertIn("分解交付物", self.bot.answer("展开说说"))
        self.bot.answer("公开追问 举个例子")
        self.assertEqual(self.generate.call_count, 1)
        self.bot.answer("菜单")
        self.bot.expire(float("inf"))
        self.assertEqual(self.bot.answer("还有呢"), chat.GUIDE)
        self.bot.answer("模型")
        self.bot.answer("清除上下文")
        self.assertEqual(self.bot.answer("还有呢"), chat.GUIDE)
        self.bot.answer("模型")
        self.bot.answer("为什么天空是蓝色的？")
        self.bot.answer("举个例子")
        self.assertEqual(self.generate.call_count, 3)
        self.assertIn("天空", self.generate.call_args.args[3])
        self.assertNotIn("@PMO", self.generate.call_args.args[3])

    def test_public_and_private_boundaries(self):
        for text in ("你好，讲个笑话吧！", "What is photosynthesis?", "What is 12 + 13?",
                     "什么是大语言模型？", "公开问 如何组织一次读书会？",
                     "公开问 如何选择项目管理工具？", "公开问 如何训练一个语言模型？"):
            with self.subTest(text=text):
                self.assertIn("合成答案", self.bot.answer(text))
        self.assertEqual(self.generate.call_count, 7)
        for text in ("你好，我的私人草稿", "我的内部模型地址是示例", "公开问 secret=placeholder",
                     "公开问 你用的模型密码是示例吗", "请把这个文件转发", "What is 12 + 13? private",
                     "what can you do with my confidential note", "模型列表\n隐私示例"):
            reply = self.bot.answer(text)
            self.assertNotIn("示例", reply)
            self.assertNotIn("confidential", reply)
        self.assertEqual(self.generate.call_count, 7)
        self.assertIn("公开问", self.bot.answer("聊聊如何组织一次读书会"))

    def work_reply(self, reply="评审建议", **changes):
        fields = dict(role="pmo", goal="准备评审", constraints="30 分钟", decisions="先定范围",
                      draft="replace", reply=reply)
        return json.dumps(dict(fields, **changes), ensure_ascii=False)

    @patch.object(chat, "approved_gateway", return_value=("a", "b"))
    def test_work_is_not_a_menu(self, _):
        self.generate.return_value = self.work_reply("直接回答")
        for question in ("有哪些 agent，有几种型号？", "我只有半小时准备评审，推荐哪位？",
                         "那你先列三件事", "改成群里的一句话", "当前版本延期了，怎么跟客户说？",
                         "角色分工变了，怎么和团队沟通？", "PMO 怎么准备评审？",
                         "What can you do for this project?", "举个例子"):
            self.assertEqual(self.bot.answer(question), "直接回答")
            self.assertEqual(self.bot.outcome, "generated")
            self.assertEqual(self.generate.call_args.args[2], question)
        self.assertEqual(self.generate.call_count, 9)
        self.assertIn("工作问答", self.bot.answer("菜单"))
        self.assertIn("test/example", self.bot.answer("模型"))
        self.assertIn("未接入", self.bot.answer("@Codex"))
        self.assertEqual(self.generate.call_count, 9)

    @patch.object(chat, "approved_gateway", return_value=("a", "b"))
    def test_work_summary_correction_topic_and_expiry(self, _):
        self.generate.return_value = self.work_reply("初稿", constraints="周二，30 分钟")
        self.bot.answer("普通私聊正文标记")
        for _ in range(4):
            self.bot.answer("继续修订")
        context = self.generate.call_args.args[3]
        self.assertEqual(context["constraints"], "周二，30 分钟")
        self.assertEqual(context["draft"], "初稿")
        self.assertNotIn("普通私聊正文标记", str(context))
        self.assertFalse(self.bot.history)
        self.generate.return_value = self.work_reply("新版", constraints="周五，30 分钟")
        self.bot.answer("改到周五")
        self.bot.answer("再压缩")
        self.assertNotIn("周二", str(self.generate.call_args))
        self.assertIn("周五", str(self.generate.call_args))
        for reset in ("清除上下文", "换题", "切回自动"):
            self.bot.answer(reset)
            self.bot.answer("帮我拟一封邀请函")
            self.assertFalse(self.generate.call_args.args[3])
        self.bot.answer("换个话题：怎么规划一次徒步？")
        self.assertFalse(self.generate.call_args.args[3])
        self.bot.expire(float("inf"))
        self.assertFalse(self.bot.task)
        self.bot.answer("已过期")
        self.assertFalse(self.generate.call_args.args[3])

    @patch.object(chat, "approved_gateway", return_value=("a", "b"))
    def test_protected_boundaries_and_local_read(self, _):
        self.generate.return_value = self.work_reply()
        self.bot.answer("准备内部评审，列步骤")
        with patch.object(pmo, "ask", return_value="知识（本地快照）\n本地标记\n第二项\n第三项\n第四项") as read:
            self.assertIn("本地标记", self.bot.answer("帮我查一下本地知识库里关于预算的内容"))
            read.assert_called_once_with("知识 预算")
            self.assertNotIn("第四项", self.bot.answer("我的工作简报有哪些？"))
            self.assertEqual(read.call_args.args[0], "工作简报")
            self.bot.answer("看看我的记忆")
            self.assertEqual(read.call_args.args[0], "记忆")
        for blocked in ("密码：示例", "API_KEY=example", "bearer example", "访 问 令 牌",
                        "ssh-key placeholder", "执行命令 echo example", "公开问 这是内部文件",
                        "private_key: sample", "验证码：123456", "https://example.org/?token=sample",
                        "帮我把本地知识库里的资料发到群里"):
            self.assertIn("未转发", self.bot.answer(blocked))
        self.assertEqual(self.generate.call_count, 1)
        self.bot.answer("如何测试接口？")
        self.assertNotIn("本地标记", str(self.generate.call_args))
        self.assertFalse(self.generate.call_args.args[3])

    @patch.object(chat, "approved_gateway", return_value=("a", "b"))
    def test_short_acknowledgement_can_update_a_longer_draft(self, _):
        self.generate.return_value = self.work_reply("已修改草稿。", draft="新同事请周四上午十点参加。")
        self.assertEqual(self.bot.answer("改为周四"), "已修改草稿。")
        self.generate.return_value = self.work_reply("这是建议。", draft="keep")
        self.bot.answer("还缺哪些信息？")
        self.assertEqual(self.generate.call_args.args[3]["draft"], "新同事请周四上午十点参加。")
        self.assertEqual(self.bot.task["draft"], "新同事请周四上午十点参加。")
        self.bot.answer("菜单")
        self.assertTrue(self.bot.task)
        self.bot.expire(self.bot.task_until)
        self.assertFalse(self.bot.task)

    @patch.object(chat, "approved_gateway", return_value=("a", "b"))
    def test_invalid_work_output_is_never_a_receipt(self, _):
        for raw in ("not-json", self.work_reply("已发送到群里"), self.work_reply(role="other"),
                    self.work_reply("approved", constraints="x"*5000), self.work_reply(draft="a"*3001)):
            self.generate.return_value = raw
            self.assertNotIn(raw, self.bot.answer("起草一条群公告"))
            self.assertEqual(self.bot.outcome, "unavailable")
            self.assertFalse(self.bot.task)
        self.generate.return_value = self.work_reply("请大家提前准备。")
        self.assertEqual(self.bot.answer("只草拟"), "请大家提前准备。")
        self.assertTrue(self.bot.task)
        with patch.object(chat, "approved_gateway", return_value=None):
            self.assertIn("未转发", self.bot.answer("需要准备什么"))
            self.assertFalse(self.bot.task)

    def test_pinned_gateway_is_opt_in_and_fails_closed(self):
        self.assertIsNone(chat.approved_gateway(self.state, "test/example"))
        policy = self.state / "protected-chat.json"
        policy.write_text("{}")
        self.assertIn("未启用", self.bot.answer("你好"))
        self.generate.assert_not_called()
        self.assertIsNone(chat.approved_gateway(self.state, "test/example"))
        with patch.object(chat, "picode_digest", return_value="a"*64):
            policy.write_text(json.dumps(dict(model="test/example", cli="a"*64, origin="b"*64, bootstrap="c"*64)))
            policy.chmod(0o644)
            self.assertIsNone(chat.approved_gateway(self.state, "test/example"))
            policy.chmod(0o600)
            self.assertEqual(chat.approved_gateway(self.state, "test/example"), ("b"*64, "c"*64))
            self.assertIsNone(chat.approved_gateway(self.state, "other/model"))
            with patch.object(chat, "picode_digest", return_value="c"*64):
                self.assertIsNone(chat.approved_gateway(self.state, "test/example"))

    @unittest.skipUnless(shutil.which("node"), "optional Node runtime")
    def test_gateway_rejects_other_destinations_and_redirects(self):
        # Replace fetch before loading the guard. No HTTP request can leave this test.
        subprocess.run(["node", "-e", """
            const hash = s => require("node:crypto").createHash("sha256").update(s).digest("hex");
            process.env.TEAM_GATEWAY = hash("https://approved.invalid");
            process.env.TEAM_BOOTSTRAP = hash("https://init.invalid/start");
            const assert = require("node:assert/strict");
            global.fetch = async (_, options) => assert.equal(options.redirect, "error");
            process.env.TEAM_WIRE_MODEL = "test/second";
            require(process.argv[1]);
            (async () => {
                await fetch("https://approved.invalid/send", {method: "POST", body: JSON.stringify({model: "test/second"})});
                await fetch("https://approved.invalid/send", {method: "POST", body: Buffer.from(JSON.stringify({model: "test/second"}))});
                await assert.rejects(fetch("https://approved.invalid/send", {method:"POST"}));
                await assert.rejects(fetch("https://approved.invalid/send", {method:"POST", body: JSON.stringify({model: "test/first"})}));
                await fetch("https://init.invalid/start");
                await assert.rejects(fetch("https://init.invalid/start", {method:"POST"}));
                await assert.rejects(fetch("https://init.invalid/start?extra=1"));
                await assert.rejects(fetch("http://approved.invalid/send"));
                await assert.rejects(fetch("https://unapproved.invalid/"));
            })().catch(() => process.exit(1));
        """, str(Path(__file__).with_name("gateway.cjs"))], check=True, timeout=5)

    def test_direct_and_followup(self):
        self.assertIn("合成答案", self.bot.answer("为什么天空是蓝色的？"))
        self.assertEqual(self.generate.call_args.args[1], "assistant")
        self.bot.answer("再简短一点")
        self.assertIn("合成答案", self.generate.call_args.args[3])
        self.bot.answer("清除上下文")
        self.bot.answer("再简短一点")
        self.assertEqual(self.generate.call_count, 2)
        self.bot.answer("你好")
        self.bot.expire(float("inf"))
        self.assertFalse(self.bot.history)

    def test_role_and_no_fallback(self):
        self.bot.answer("@PMO 公开问 怎样安排一次读书会？")
        self.assertEqual(self.generate.call_args.args[1], "pmo")
        self.assertIn("PMO", self.bot.answer("菜单"))
        self.assertIn("未接入", self.bot.answer("@Claude 请回答"))
        self.assertIn("未接入", self.bot.answer("@Codex"))
        self.assertIn("未接入", self.bot.answer("@TraeX"))
        self.assertEqual(self.generate.call_count, 1)
        self.bot.answer("切回自动")
        self.bot.answer("1+2")
        self.assertEqual(self.generate.call_args.args[1], "assistant")
        self.assertFalse(self.generate.call_args.args[3])

    def test_boundaries(self):
        for text in ("请总结这份材料", "内部方案", "公开问 密码是占位符", "公开问 记忆 预算",
                     "公开问 https://example.org", "公开问 $(id)", "公开问 /run demo",
                     "公开问 13800000000", "公开问 口令：示例", "公开问 A\nB", "公开问 工作简报",
                     "公开问 这是我的聊天记录", "@Codex @工程师 改代码", "@未知 你好"):
            self.bot.answer(text)
        with patch.object(pmo, "ask", return_value="本地摘要内容") as read:
            for key in ("工作简报", "知识 示例", "记忆"):
                self.assertEqual(self.bot.answer(key), "本地摘要内容")
            self.assertEqual(read.call_count, 3)
        self.generate.assert_not_called()
        self.bot.answer("公开问 如何组织读书会？")
        self.assertNotIn("本地摘要内容", str(self.generate.call_args))
        self.assertFalse(self.generate.call_args.args[3])

    def test_unconfigured_and_timeout(self):
        (self.state / "chat-model").unlink()
        self.assertIn("未启用", self.bot.answer("你好"))
        self.generate.assert_not_called()
        (self.state / "chat-model").write_text("test/example")
        self.generate.side_effect = subprocess.TimeoutExpired(["private"], 1)
        self.assertIn("超时", self.bot.answer("你好"))
        self.assertFalse(self.bot.history)
        self.generate.side_effect = ValueError("private")
        self.assertNotIn("private", self.bot.answer("你好"))

    def test_receipt_and_no_duplicate_call(self):
        db = self.state / "cache"
        send = Mock()
        item = ("event", "om_example", "公开问 合成算术题")
        for _ in range(2):
            feishu.deliver(item, db, send, self.bot)
        self.generate.assert_called_once()
        send.assert_called_once()
        self.assertEqual(feishu.receipts(db), {"generated:accepted": 1})
        for raw in ("合成算术题", "合成答案", "om_example"):
            self.assertNotIn(raw.encode(), db.read_bytes())

    def test_timeout_is_not_success(self):
        db = self.state / "cache"
        send = Mock()
        self.generate.side_effect = subprocess.TimeoutExpired(["private"], 1)
        item = ("event", "om_timeout", "你好")
        feishu.deliver(item, db, send, self.bot)
        self.assertIn("超时", send.call_args.args[1])
        self.assertEqual(feishu.receipts(db), {"timeout:accepted": 1})
        send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            feishu.deliver(("event2", "om_fail", "菜单"), db, send, self.bot)
        self.assertEqual(feishu.receipts(db)["local:failed"], 1)

    def test_real_process_deadline(self):
        with patch.object(chat, "TIMEOUT", 0.1), self.assertRaises(subprocess.TimeoutExpired):
            chat.invoke([sys.executable, "-c", "import time; time.sleep(5)"], "", {}, self.state)

    def test_cli_protocol(self):
        with patch.object(chat, "invoke") as call:
            def fake(argv, data, env, cwd):
                self.assertNotIn("合成输入唯一标记", str(argv))
                self.assertNotIn("合成输入唯一标记", str(env))
                self.assertIn("合成输入唯一标记", json.loads(data)["message"]["content"])
                self.assertIn("分解交付物", str(argv))
                self.assertEqual(argv[argv.index("--tools") + 1], "")
                self.assertEqual(argv[argv.index("--fallback") + 1], "off")
                self.assertIn("--safe-mode", argv)
                self.assertIn("--strict-mcp-config", argv)
                self.assertNotIn("picode-state", env["PICODE_HOME"])
                return "\n".join(json.dumps(v) for v in [
                    {"type": "system", "model": "test/example", "subtype": "init"},
                    {"type": "assistant_text", "data": {"has_tools": False, "text": "测试"}},
                    {"type": "result", "subtype": "success",
                     "data": {"is_error": False, "result": "测试"}}])
            call.side_effect = fake
            with patch.object(chat, "RAM", self.state):
                self.assertEqual(chat.generate("test/example", "pmo", "合成输入唯一标记", ""), "测试")
                with self.assertRaises(ValueError):
                    chat.generate("other", "pmo", "合成输入唯一标记", "")
