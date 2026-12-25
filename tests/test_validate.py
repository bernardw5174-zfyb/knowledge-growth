"""Behavior tests for scripts/validate.py (core invariant checks)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VALIDATE = ROOT / "scripts" / "validate.py"


class ValidateScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tempdir.name) / "starter"
        system_dir = self.workspace / "vault" / "00-系统"
        system_dir.mkdir(parents=True)
        # 从真实仓库拷贝版本声明文件，保证与产品线 fixture 同步
        for name in ("manifest.yaml", "schema.md"):
            shutil.copy(ROOT / "vault" / "00-系统" / name, system_dir / name)
        readme = self.workspace / "README.md"
        m = __import__("re").search(
            r"当前版本\*\*：v([0-9.]+)", (ROOT / "README.md").read_text(encoding="utf-8")
        )
        readme.write_text(f"# README\n\n- **当前版本**：v{m.group(1)}（正式版）。\n", encoding="utf-8")
        self.knowledge = self.workspace / "vault" / "学习" / "01-知识"
        (self.knowledge / "_drafts").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def run_validate(self) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["STARTER_ROOT"] = str(self.workspace)
        return subprocess.run(
            [sys.executable, str(VALIDATE)],
            env=env,
            text=True,
            capture_output=True,
        )

    def test_clean_workspace_passes(self) -> None:
        result = self.run_validate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("validate: OK", result.stdout)

    def test_active_page_without_confirmed_at_is_error(self) -> None:
        (self.knowledge / "无确认页.md").write_text(
            "---\ntitle: 无确认页\nstatus: active\n---\n正文\n", encoding="utf-8"
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 2)  # 2026-09-27 起 promotion 缺 confirmed_at 升 ERROR
        self.assertIn("promotion-error", result.stdout)
        self.assertIn("缺 confirmed_at", result.stdout)

    def test_compliant_active_page_is_not_warned(self) -> None:
        (self.knowledge / "_drafts" / "合规页.md").write_text(
            "---\ntitle: 前身\nstatus: draft\n---\n草稿\n", encoding="utf-8"
        )
        (self.knowledge / "合规页.md").write_text(
            "---\ntitle: 合规页\nstatus: active\nconfirmed_at: 2026-09-09\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("promotion-warn", result.stdout)

    def test_absolute_path_leak_is_warned(self) -> None:
        (self.knowledge / "_drafts" / "泄露草稿.md").write_text(
            "---\ntitle: 泄露草稿\nstatus: draft\n---\n原始路径见 /Users/someone/tmp\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertIn("privacy-warn", result.stdout)

    def test_version_line_drift_is_error(self) -> None:
        manifest = self.workspace / "vault" / "00-系统" / "manifest.yaml"
        text = __import__("re").sub(
            r'starter_version:\s*"[^"]+"', 'starter_version: "9.9.9"', manifest.read_text(encoding="utf-8")
        )
        manifest.write_text(text, encoding="utf-8")
        result = self.run_validate()
        self.assertEqual(result.returncode, 2)
        self.assertIn("version-error", result.stdout)

    def test_active_with_superseded_by_is_warned(self) -> None:
        (self.knowledge / "被取代页.md").write_text(
            "---\ntitle: 被取代页\nstatus: active\nconfirmed_at: 2026-09-09\nsuperseded_by: [[新页]]\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)  # supersede 仍 WARN；confirmed_at 已补避免 promotion-error 干扰
        self.assertIn("supersede-warn", result.stdout)
        self.assertIn("status=active 却带 superseded_by", result.stdout)

    def test_superseded_by_broken_link_is_warned(self) -> None:
        (self.knowledge / "旧页.md").write_text(
            "---\ntitle: 旧页\nstatus: frozen\nsuperseded_by: [[不存在的页]]\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertIn("supersede-warn", result.stdout)
        self.assertIn("指向页不存在", result.stdout)

    def test_frozen_without_superseded_by_is_silent_by_default(self) -> None:
        (self.knowledge / "冻结页.md").write_text(
            "---\ntitle: 冻结页\nstatus: frozen\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("supersede-note", result.stdout)

    def test_frozen_without_superseded_by_shown_in_verbose(self) -> None:
        (self.knowledge / "冻结页.md").write_text(
            "---\ntitle: 冻结页\nstatus: frozen\n---\n正文\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["STARTER_ROOT"] = str(self.workspace)
        result = subprocess.run(
            [sys.executable, str(VALIDATE), "--verbose"],
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("supersede-note", result.stdout)


    def test_frontmatter_quoted_colon_and_hash_in_quotes_ok(self) -> None:
        (self.knowledge / "_drafts" / "引号含井号冒号.md").write_text(
            '---\ntitle: "A # B: C"\nstatus: draft\nurl: https://example.com/x\n---\n正文\n',
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("frontmatter-warn", result.stdout)

    def test_frontmatter_unquoted_colon_warns(self) -> None:
        (self.knowledge / "_drafts" / "未引号冒号.md").write_text(
            "---\ntitle: 主标题: 副标题\nstatus: draft\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertIn("frontmatter-warn", result.stdout)
        self.assertIn("未加引号的 ': '", result.stdout)

    def test_frontmatter_version_trailing_zero(self) -> None:
        (self.knowledge / "_drafts" / "尾零未引号.md").write_text(
            "---\ntitle: 测试\nversion: 8.10  # 注释\nstatus: draft\n---\n正文\n",
            encoding="utf-8",
        )
        (self.knowledge / "_drafts" / "尾零已引号.md").write_text(
            '---\ntitle: 测试\nversion: "8.10"\nstatus: draft\n---\n正文\n',
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertIn("尾零未引号.md", result.stdout)
        self.assertNotIn("尾零已引号.md", result.stdout)

    def test_frontmatter_block_scalar_and_hr_not_false_positive(self) -> None:
        (self.knowledge / "_drafts" / "块标量.md").write_text(
            "---\ntitle: 块标量\nsummary: |\n  note: 内容: 带冒号\nstatus: draft\n---\n正文\n",
            encoding="utf-8",
        )
        (self.knowledge / "_drafts" / "分隔线开头.md").write_text(
            "---\n这是一段直接以分隔线开头的正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("frontmatter-warn", result.stdout)

    def test_frontmatter_unclosed_warns_and_archive_skipped(self) -> None:
        (self.knowledge / "_drafts" / "未闭合.md").write_text(
            "---\ntitle: 忘记闭合\nstatus: draft\n",
            encoding="utf-8",
        )
        arch = self.knowledge / "_archive"
        arch.mkdir(parents=True)
        (arch / "归档坏页.md").write_text(
            "---\ntitle: 旧页: 带冒号\nversion: 8.10\n---\n正文\n",
            encoding="utf-8",
        )
        result = self.run_validate()
        self.assertEqual(result.returncode, 0)
        self.assertIn("未闭合.md", result.stdout)
        self.assertNotIn("归档坏页.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
