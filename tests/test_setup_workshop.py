from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _setup as setup


class FirstWorkshopProtection(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.workshop = self.home / "opencode-workshop"
        self.clone = self.workshop / "practice" / "devtips-b-rsi-starter"
        self.clone.mkdir(parents=True)
        (self.clone / "README.md").write_text("keep me", encoding="utf-8")

    def test_nested_clone_skips_prompt_and_preserves_files(self):
        with patch.object(setup, "ROOT", self.clone), patch(
            "builtins.input", side_effect=AssertionError("no prompt expected")
        ), redirect_stdout(StringIO()) as out:
            setup.tidy_workshop(self.home, False)
        self.assertIn("退避・削除せず", out.getvalue())
        self.assertEqual((self.clone / "README.md").read_text(), "keep me")

    def test_empty_answer_keeps_a_separate_first_workshop(self):
        with patch.object(setup, "ROOT", self.home / "other"), patch.object(
            sys.stdin, "isatty", return_value=True
        ), patch("builtins.input", return_value=""), redirect_stdout(StringIO()):
            setup.tidy_workshop(self.home, False)
        self.assertTrue(self.clone.is_dir())

    def test_access_denied_on_backup_continues_the_setup(self):
        with patch.object(setup, "ROOT", self.home / "other"), patch.object(
            sys.stdin, "isatty", return_value=True
        ), patch("builtins.input", return_value="1"), patch.object(
            Path, "rename", side_effect=PermissionError("access denied")
        ), redirect_stdout(StringIO()) as out:
            setup.tidy_workshop(self.home, False)
        self.assertIn("元の場所に残して", out.getvalue())
        self.assertTrue(self.clone.is_dir())
