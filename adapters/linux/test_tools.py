"""Synthetic only. No production workspace, SDK send or gateway required."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core import operations
from . import chat, workspace


class Policy(unittest.TestCase):
    def test_direct(self):
        self.assertEqual(operations.parse("请在默认工作区修改 calc.py，把减法改为加法并运行测试").file, "calc.py")
        self.assertEqual(operations.parse("项目 sample：查看 Git diff").project, "sample")
        self.assertEqual(operations.parse("工作区：创建 a.py 并修改 b.py").action, "project")
        self.assertIsNone(operations.parse("举例：工作区：创建 x.py"))
        self.assertIsNone(operations.parse("公开问 工作区：运行测试"))
        for body in ("修改 ../x.py", "创建 a.py 并删除 b.py", "读取 /etc/passwd", "运行 bash",
                     "修改 a.py 并发布", "读取 .env", "修改 a.py/b",
                     "修改 a.py 并推送", "修改 a.py 运行命令", "修改 a.py\n改 b.py"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                operations.parse("工作区：" + body)

    def test_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            bot = chat.Conversation(state)
            with patch.object(workspace, "execute") as run:
                self.assertIn("未执行", bot.answer("工作区：运行测试"))
                run.assert_not_called()

    def test_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            workspace.initialize(state, "demo")
            root = state / "workspaces/demo/files"
            file = root / "calc.py"
            other = state / "unrelated"
            other.write_text("private")
            for link in (lambda: file.symlink_to(other), lambda: os.link(other, file)):
                link()
                with self.assertRaises((ValueError, OSError)):
                    workspace.snapshot(root)
                file.unlink()
            file.write_text("password = 'fixture'")
            with self.assertRaises(ValueError):
                workspace.snapshot(root)
            file.write_text("x = 3")
            task = operations.parse("项目 demo：修改 calc.py，让 x 等于 8")
            with patch.object(workspace, "edit", side_effect=subprocess.TimeoutExpired("fixture", 1)):
                with self.assertRaises(subprocess.TimeoutExpired):
                    workspace.execute(state, task, "model", ("fixed", "fixed"))
            self.assertEqual(file.read_text(), "x = 3")
            with self.assertRaises(workspace.VerificationFailed):
                workspace.execute(state, operations.parse("项目 unknown：列出文件"), "model", ("a", "b"))

    def test_preconditions(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            workspace.initialize(state, "default")
            root = state / "workspaces/default/files"
            file = root / "calc.py"
            file.write_text("x=1")
            with patch.object(workspace, "edit") as edit:
                for text in ("创建 calc.py", "修改 missing.py"):
                    with self.assertRaises(ValueError):
                        workspace.execute(state, operations.parse("工作区：" + text), "m", ("a", "b"))
                edit.assert_not_called()
            with patch.object(workspace, "edit", return_value="x=2"), \
                    patch.object(workspace, "check", return_value=False):
                with self.assertRaisesRegex(workspace.VerificationFailed, "未写入"):
                    workspace.execute(state, operations.parse("工作区：修改 calc.py 并运行测试"), "m", ("a", "b"))
                self.assertEqual(file.read_text(), "x=1")
