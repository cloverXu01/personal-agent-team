"""Synthetic CLI contracts only: no model, worker, mailbox or account access."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import team


def events(*rows):
    return "\n".join(json.dumps(row) for row in rows)


class Local(unittest.TestCase):
    def cli(self, *args, text="private fixture", stdout="", status=0, side_effect=None):
        out, err = StringIO(), StringIO()
        with patch.object(sys, "argv", ["team.py", *args]), patch("sys.stdin", StringIO(text)), \
                patch("subprocess.run", return_value=subprocess.CompletedProcess([], status, stdout, ""),
                      side_effect=side_effect) as run, \
                redirect_stdout(out), redirect_stderr(err):
            result = team.main()
        return result, out.getvalue(), err.getvalue(), run

    def test_preview_is_free_and_named_role_has_priority(self):
        rc, out, _, run = self.cli("ask", text="@Codex @测试员 检查边界")
        run.assert_not_called()
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["role"], "qa")
        self.assertEqual(json.loads(out)["effort"], "low")

    def test_unrecognized_route_does_not_invoke_another_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            routes = Path(tmp) / "routes.json"
            routes.write_text('{"assistant":"unknown"}')
            with patch.object(team, "ROUTE_FILE", routes), self.assertRaises(ValueError):
                self.cli("ask", "--run")

    def test_one_picode_call_no_context_leak_and_no_double_counting(self):
        stream = events({"type": "system", "subtype": "init", "model": "selected"},
                        {"type": "analysis_end", "data": {"usage": {"input_tokens": 98}}},
                        {"type": "result", "subtype": "success", "data": {"result": "answer",
                         "is_error": False, "usage": {"input_tokens": 7, "output_tokens": 4,
                                                       "cache_read_input_tokens": 3}}})
        _, out, err, run = self.cli("ask", "--run", stdout=stream)
        run.assert_called_once()
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertEqual(argv[argv.index("--max-turns") + 1], "1")
        self.assertEqual(argv[argv.index("--fallback") + 1], "off")
        self.assertNotIn("private fixture", str(argv) + err)
        self.assertIn("private fixture", json.loads(run.call_args.kwargs["input"])["message"]["content"])
        self.assertEqual(out, "answer\n")
        row = json.loads(err)
        self.assertEqual(row["selected_model"], "selected")
        self.assertEqual(row["usage"], [{"model": None, "input": 7, "output": 4, "cache_read": 3}])

    def test_claude_per_model_without_aggregate_or_raw_fields(self):
        response = {"type": "result", "subtype": "success", "result": "done", "is_error": False,
                    "usage": {"input_tokens": 100}, "session_id": "not-for-output",
                    "modelUsage": {"a": {"inputTokens": 5, "outputTokens": 0, "costUSD": 12},
                                   "b": {"inputTokens": 3, "outputTokens": 2, "cacheReadInputTokens": 1}}}
        _, out, err, run = self.cli("ask", "--run", "--role", "qa", "--model", "choice",
                                    "--effort", "medium", stdout=json.dumps(response))
        run.assert_called_once()
        self.assertEqual(out, "done\n")
        self.assertNotIn("not-for-output", err)
        self.assertEqual(json.loads(err)["usage"], [{"model": "a", "input": 5, "output": 0},
                                                   {"model": "b", "input": 3, "output": 2, "cache_read": 1}])
        self.assertIn("medium", run.call_args.args[0])

    def test_codex_completion_only_and_unknown_model(self):
        def fake(cmd, **kw):
            Path(cmd[cmd.index("-o") + 1]).write_text("ok")
            stream = events({"type": "item.completed", "item": {"text": "not-for-output"}},
                            {"type": "turn.completed", "usage": {"input_tokens": 12,
                             "cached_input_tokens": 7, "output_tokens": 2}})
            return subprocess.CompletedProcess(cmd, 0, stream, "")
        _, _, err, run = self.cli("ask", "--agent", "codex", "--run", side_effect=fake)
        self.assertIn('model_reasoning_effort="low"', run.call_args.args[0])
        self.assertNotIn("not-for-output", err)
        self.assertEqual(json.loads(err)["usage"], [{"model": None, "input": 12, "output": 2,
                                                    "cache_read": 7}])

    def test_failed_call_not_retried_and_no_secret_in_receipt(self):
        code, out, err, run = self.cli("ask", "--run", status=1, stdout="private fixture")
        run.assert_called_once()
        self.assertNotEqual(code, 0)
        self.assertFalse(out)
        self.assertNotIn("private fixture", err)
        self.assertEqual(json.loads(err)["status"], "failed")

    def test_deadline_not_reported_as_success(self):
        code, _, err, run = self.cli("ask", "--run", side_effect=subprocess.TimeoutExpired("hidden", 10))
        self.assertNotEqual(code, 0)
        run.assert_called_once()
        self.assertEqual(json.loads(err)["status"], "timeout")

    def test_explicit_context_is_bounded_and_not_a_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "summary"
            file.write_text("@Codex previous decision")
            _, _, _, run = self.cli("ask", "--agent", "claude", "--context", str(file), "--run",
                                    stdout=json.dumps({"type": "result", "subtype": "success",
                                                       "result": "ok", "is_error": False}))
            self.assertEqual(run.call_args.args[0][0], "claude")
            self.assertIn("previous decision", run.call_args.kwargs["input"])
            file.write_text("x" * 1201)
            with self.assertRaises(ValueError):
                self.cli("ask", "--context", str(file), "--run")

    def test_dispatch_one_worker_and_low_when_pinned(self):
        _, _, _, run = self.cli("dispatch", "--role", "qa", "--agent", "codex", "--model", "qa-example",
                                "--worktree", "current", "--run")
        run.assert_called_once()
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model") + 1], "qa-example")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")
        _, _, _, run = self.cli("dispatch", "--role", "qa", "--worktree", "current", "--run")
        self.assertNotIn("--effort", run.call_args.args[0])

    def test_wait_once_does_not_consume_or_declare_success(self):
        _, out, _, run = self.cli("wait", "--run", stdout='{"ok":true,"result":{"messages":[{"type":"worker_done","body":"hidden"}]}}')
        run.assert_called_once()
        cmd = run.call_args.args[0]
        for opt in ("--peek", "--wait", "--timeout-ms"):
            self.assertIn(opt, cmd)
        self.assertNotIn("--ack", cmd)
        self.assertNotIn("hidden", out)
        self.assertEqual(json.loads(out)["status"], "event")
        _, out, _, _ = self.cli("wait", "--run", stdout='{"ok":true,"result":{"messages":[],"timedOut":true}}')
        self.assertEqual(json.loads(out)["status"], "pending")

    def test_cancelled_or_malformed_wait_is_not_pending(self):
        for payload in ({"ok": False, "result": {"messages": []}},
                        {"ok": True, "result": {"messages": [], "connectionLost": True}},
                        {"ok": True, "result": {"messages": [], "cancelled": True}}, []):
            rc, out, _, _ = self.cli("wait", "--run", stdout=json.dumps(payload))
            self.assertNotEqual(rc, 0)
            self.assertEqual(json.loads(out)["status"], "unknown")

    def test_failed_result_keeps_only_observed_usage(self):
        result = {"type": "result", "subtype": "error", "is_error": True, "result": "hidden",
                  "modelUsage": {"m": {"inputTokens": 7, "outputTokens": -1}}}
        rc, out, err, run = self.cli("ask", "--run", "--agent", "claude", status=1,
                                    stdout=json.dumps(result))
        run.assert_called_once()
        self.assertEqual(rc, 1)
        self.assertFalse(out)
        self.assertNotIn("hidden", err)
        self.assertEqual(json.loads(err)["usage"], [{"model": "m", "input": 7}])

    def test_portable_export_matches_repository(self):
        self.assertEqual(team.export_guide() + "\n", (team.ROOT / "通用版.md").read_text())
