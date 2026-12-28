"""Project boundaries; real model and namespace checks live in probe_project."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import operations
from . import workspace


class Projects(unittest.TestCase):
    def test_scoped(self):
        self.assertEqual(operations.parse("请在项目 demo 里找出加法错误，修改实现和调用方并跑测试").project, "demo")
        self.assertEqual(operations.parse("工作区：读取 src/lib/math.ts").file, "src/lib/math.ts")
        self.assertEqual(operations.parse("工作区：创建 config/example.json，值为 3").action, "create")
        self.assertIsNone(operations.parse("举例：请在工作区修改实现"))
        self.assertIsNone(operations.parse("项目管理有什么方法"))
        self.assertIsNone(operations.parse("工作区支持什么功能"))
        request = operations.parse("请在工作区修改 src/lib.py，先给出建议，不要运行测试")
        self.assertEqual(request.action, "project")
        self.assertFalse(request.tests)
        for path in ("../a.py", "/etc/a.py", "a/../x.py", "src/.git/x.py", "a//b.py",
                     "src/.env", "src/keys.pem", "node_modules/a.js", "private/id_rsa"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                operations.parse("工作区：修改 " + path)

    def test_tree(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tree = {"src/a.py": "a = 0", "tests/test_a.py": "pass", "config/dev.toml": "a=1"}
            workspace.copy(root / "files", tree)
            self.assertEqual(workspace.snapshot(root / "files"), tree)
            (root / "files/link").symlink_to(root)
            with self.assertRaises((OSError, ValueError)):
                workspace.snapshot(root / "files")

    def test_proposal_needs_matching_project_and_unchanged_base(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            workspace.initialize(state, "default")
            workspace.initialize(state, "demo")
            folder = state / "workspaces/default/files"
            (folder / "a.py").write_text("x = 1")
            pending = {}
            def go(text):
                return workspace.execute(state, operations.parse(text), "model", ("a", "b"), pending=pending)
            with patch.object(workspace, "project", return_value=({"a.py": "x = 2"}, "")), \
                    patch.object(workspace, "run", return_value="a.py"):
                reply = go("工作区：把 x 改成二")
                code = pending["code"]
                self.assertIn(code, reply)
                self.assertEqual((folder / "a.py").read_text(), "x = 1")
                with self.assertRaises(ValueError):
                    go("项目 demo：确认应用 " + code)
                go("工作区：把 x 改成二")
                (folder / "a.py").write_text("x = 3")
                with self.assertRaises(ValueError):
                    go("工作区：确认应用 " + pending["code"])
                self.assertEqual((folder / "a.py").read_text(), "x = 3")
