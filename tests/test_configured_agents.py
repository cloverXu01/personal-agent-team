from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import team


class ConfiguredAgents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "agents.json"
        location = patch.object(team, "LOCAL_AGENTS", self.config)
        location.start()
        self.addCleanup(location.stop)

    def configure(self, **values):
        self.config.write_text(json.dumps(values), encoding="utf-8")

    def cli(self, *args, text="整理清单"):
        out, err = StringIO(), StringIO()
        with patch.object(sys, "argv", ["team.py", *args]), patch("sys.stdin", StringIO(text)), \
                redirect_stdout(out), redirect_stderr(err):
            status = team.main()
        return status, out.getvalue(), err.getvalue()

    def test_text_command_runs_with_stdin_and_returns_plain_text(self):
        helper = self.root / "reviewer with spaces.py"
        helper.write_text("import sys\nprint(sys.argv[1] + sys.stdin.read().split('任务：\\n')[-1])")
        self.configure(agents={"review": {"command": [sys.executable, str(helper), "结果="]}},
                       routes={"qa": "review"}, dispatch_routes={"qa": "orca-review"})
        text = "逐字检查 $(example) 和 @其他人"
        status, out, err = self.cli("ask", "--role", "qa", "--run", text=text)
        self.assertEqual((status, out), (0, "结果=" + text + "\n"))
        receipt = json.loads(err)
        self.assertEqual((receipt["agent"], receipt["usage"], receipt["effort"]), ("review", [], None))
        self.assertNotIn(text, err)
        self.assertEqual(json.loads(self.cli("dispatch", "--role", "qa")[1])["agent"], "orca-review")

    def test_text_adapter_failure_never_publishes_output_or_retries(self):
        self.configure(agents={"review": {"command": ["example"]}})
        for code, text in ((1, "partial private output"), (0, "  ")):
            response = subprocess.CompletedProcess([], code, text, "private diagnostics")
            with self.subTest(code=code), patch("subprocess.run", return_value=response) as run:
                status, out, err = self.cli("ask", "--agent", "review", "--run")
                self.assertEqual((status, out), (1, ""))
                self.assertEqual(json.loads(err)["status"], "failed")
                self.assertNotIn("private", err)
                run.assert_called_once()

    def test_configured_and_installed_workers_support_mentions_and_legacy_mode(self):
        self.configure(agents={"review": {"worker": "native-review"}})
        found = {"ok": True, "result": {"agents": [{"id": "native-review"}]}}
        ok = subprocess.CompletedProcess([], 0, json.dumps(found), "")
        for args, text in [(("dispatch",), "@review @工程师 实现功能"),
                           (("worker", "--agent", "native-review"), "实现功能")]:
            with self.subTest(args=args), patch("subprocess.run", return_value=ok) as run:
                state = self.cli(*args, "--worktree", "current", "--run", text=text)
                self.assertEqual(state[0], 0)
                self.assertEqual(run.call_count, 2)
                lookup, start = run.call_args_list
                self.assertIn("installed", lookup.args[0])
                self.assertIn("current", lookup.args[0])
                self.assertIn("worker-start", start.args[0])
                self.assertIn("native-review", start.args[0])
                self.assertIn("实现功能", start.kwargs["input"])

    def test_bad_discovery_never_starts_worker(self):
        for payload in ({"ok": False}, {"ok": True, "result": None},
                        {"ok": True, "result": {"agents": [{"id": "other"}]}}):
            with self.subTest(payload=payload), patch("subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
                with self.assertRaises(ValueError):
                    self.cli("dispatch", "--agent", "new-agent", "--worktree", "current", "--run")
                run.assert_called_once()

    def test_unknown_ask_and_unsupported_capabilities_do_not_run(self):
        self.configure(agents={"simple": {"command": ["example"], "levels": ["daily"]},
                               "only-worker": {"worker": "example"}})
        with patch("subprocess.run") as run:
            for args in (("ask", "--agent", "missing"), ("ask", "--agent", "only-worker"),
                         ("ask", "--agent", "simple", "--level", "deep"),
                         ("ask", "--agent", "simple", "--model", "unknown"),
                         ("dispatch", "--agent", "simple"), ("dispatch", "--agent", "--flag")):
                with self.subTest(args=args), self.assertRaises((ValueError, SystemExit)):
                    self.cli(*args, "--run")
            run.assert_not_called()

    def test_legacy_routes_and_local_capability_override(self):
        self.assertEqual(team.route("@Claude Code @架构师 权衡成本")[0]["agent"], "claude")
        with self.assertRaises(ValueError):
            team.route("@TraeX 写代码")
        self.configure(agents={"trae": {"levels": ["daily", "code"]}})
        self.assertEqual(team.route("@TraeX 写代码")[0]["agent"], "trae")
        self.configure(agents={"coder": {"command": ["example"], "levels": ["code"]}})
        self.assertEqual(team.route("@coder @工程师 整理测试", dispatching=False)[0]["agent"], "coder")
        self.configure(routes={"qa": "picode"})
        self.assertEqual(team.route("修复报错", role="qa")[0]["agent"], "codex")

    def test_invalid_local_files_fail_before_execution(self):
        for config in ({"badkey": 1}, {"routes": {"qaa": "x"}}, {"routes": {"qa": ["wrong"]}},
                       {"agents": {"new": {"command": "shell string"}}},
                       {"agents": {"qa": {"command": ["example"]}}},
                       {"agents": {"review": {"worker": "-flag"}}}):
            with self.subTest(config=config), patch("subprocess.run") as run:
                self.configure(**config)
                with self.assertRaises(ValueError):
                    self.cli("ask", "--run")
                run.assert_not_called()

    def test_bot_install_and_update_preserve_private_routing(self):
        bot = self.root / ".orca/bots/pmo"
        bot.mkdir(parents=True)
        (bot / "bot.json").write_text("{}")
        (bot / "SOUL.md").write_text("# PMO\n\n## Never\nkeep this rule\n")
        installer = team.ROOT / "adapters/orca/install.py"
        def install():
            with patch.object(Path, "home", return_value=self.root), \
                    patch.object(sys, "argv", [str(installer), "pmo", "--apply"]), redirect_stdout(StringIO()):
                runpy.run_path(str(installer), run_name="__main__")
        install()
        local = bot / "team/.local/agents.json"
        local.parent.mkdir()
        local.write_text('{"agents":{"review":{"command":["example"]}},"routes":{"qa":"review"}}')
        # Simulate a v2 bot with custom text outside the two generated phrases.
        soul = bot / "SOUL.md"
        soul.write_text("# PMO\n我自己的规则。引擎：@PiCode、@Codex、@Claude、@TraeX。\n"
                        "<!-- team-router:v2 -->\n## Never\nkeep this rule\n")
        install()
        self.assertIn("我自己的规则。用 @AgentID", soul.read_text())
        self.assertTrue((bot / "SOUL.before-team-v2.md").is_file())
        result = subprocess.run([sys.executable, "-B", str(bot / "team/team.py"), "ask", "--role", "qa"],
                                input="检查清单", text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["agent"], "review")
        self.assertIn("keep this rule", (bot / "SOUL.md").read_text())
        self.assertTrue((bot / "team/example/练习材料.md").is_file())
