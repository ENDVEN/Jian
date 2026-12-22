"""CI 静态检查护栏：MODULE_INDEX 生成器只收 git 可见 .py，不收录 .gitignore 临时脚本。

2.61 事故：本地 `_tmp_probe.py`（.gitignore 命中）被 os.walk 写进 MODULE_INDEX，
本地 check_docs 通过但 push 后 CI 干净检出缺该文件 ⇒ gen_codemap --check 必红。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from scripts import gen_codemap as gc


class _FakeProc:
    def __init__(self, stdout: bytes, returncode: int = 0):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = b""


class TestGenCodemapGuard(unittest.TestCase):
    def test_git_visible_list_excludes_ignored_tmp_and_skip_dirs(self):
        with tempfile.TemporaryDirectory(prefix="jian_ci_guard_") as root:
            os.makedirs(os.path.join(root, "core"))
            os.makedirs(os.path.join(root, "design"))
            for rel in ("core/a.py", "_tmp_probe.py", "design/x.py", "docs/readme.md"):
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("X = 1\n")
            fake = _FakeProc(
                b"core/a.py\0_tmp_probe.py\0design/x.py\0docs/readme.md\0")
            with mock.patch.object(gc.subprocess, "run", return_value=fake) as run:
                got = gc.iter_py_files(root)
            self.assertEqual([rel for rel, _ in got], ["core/a.py"])
            self.assertEqual(os.path.normpath(got[0][1]),
                             os.path.normpath(os.path.join(root, "core", "a.py")))
            args = run.call_args[0][0]
            self.assertIn("--exclude-standard", args)
            self.assertIn("ls-files", args)

    def test_walk_fallback_also_skips_tmp_and_design(self):
        with tempfile.TemporaryDirectory(prefix="jian_ci_guard_") as root:
            for rel in ("core/ok.py", "tests/t.py", "_tmp_probe.py",
                        "tmp_manual.py", "design/x.py"):
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("X = 1\n")
            with mock.patch.object(gc.subprocess, "run", side_effect=FileNotFoundError):
                got = gc.iter_py_files(root)
            names = [rel for rel, _ in got]
            self.assertEqual(names, ["core/ok.py", "tests/t.py"])


if __name__ == "__main__":
    unittest.main()
