import getpass
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _harness
import _harness_session


class OpenRouterUiTests(unittest.TestCase):
    def test_ui_keys_only_child_environment(self):
        mock_key = "sk-or-v1-fake-session-only"
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(_harness, "resolve_entry", return_value=["opencode"]), \
             patch.object(_harness, "isolated_environment", return_value={"HOME": "isolated", "TMPDIR": tmp}), \
             patch.object(_harness, "check_opencode_system_config"), \
             patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(getpass, "getpass", return_value=mock_key), \
             patch.object(_harness_session, "interactive", return_value=0) as launch:
            self.assertEqual(_harness.main(["opencode", "--openrouter"]), 0)
        env = launch.call_args.args[3]
        self.assertEqual(env["HOME"], "isolated")
        self.assertEqual(env["OPENROUTER_API_KEY"], mock_key)
        db = Path(env["OPENCODE_DB"])
        self.assertEqual(db.parent.parent, Path(tmp))
        self.assertEqual(Path(env["XDG_DATA_HOME"]), db.parent / "data")
        self.assertEqual(env["LOCALAPPDATA"], env["XDG_DATA_HOME"])
        self.assertFalse(db.parent.exists())
        self.assertEqual(dict(os.environ), before)

    def test_openrouter_eval_never_copies_legacy_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "existing"
            legacy = shared / "opencode" / "auth.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text('{"openrouter":{"type":"api","key":"synthetic-old"}}', encoding="utf-8")
            env = {"XDG_DATA_HOME": str(shared), "LOCALAPPDATA": str(shared),
                   "OPENROUTER_API_KEY": "sk-or-v1-synthetic-fresh"}
            scratch = root / "session"
            scratch.mkdir()
            with patch.object(_harness_session, "use_opencode_guard"):
                args = _harness_session.eval_arguments(root, "opencode", "--eval", "openrouter",
                                                       "vendor/model", scratch, env)
            self.assertIn("openrouter/vendor/model", args)
            self.assertEqual(env["XDG_DATA_HOME"], str(scratch / "data"))
            self.assertEqual(env["LOCALAPPDATA"], str(scratch / "data"))
            self.assertEqual(env["OPENCODE_DB"], str(scratch / "opencode.db"))
            self.assertEqual(env["OPENROUTER_API_KEY"], "sk-or-v1-synthetic-fresh")
            self.assertEqual(list((scratch / "data").iterdir()), [])
            self.assertIn("synthetic-old", legacy.read_text(encoding="utf-8"))

    def test_refuses_piped_or_visible_key(self):
        with patch.object(sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "通常のターミナル"):
                _harness.prompt_openrouter_key()
        with patch.object(sys.stdin, "isatty", return_value=True):
            with patch.object(getpass, "getpass", side_effect=getpass.GetPassWarning):
                with self.assertRaisesRegex(ValueError, "非表示"):
                    _harness.prompt_openrouter_key()
            with patch.object(getpass, "getpass", return_value="not-a-key"):
                with self.assertRaisesRegex(ValueError, "形式"):
                    _harness.prompt_openrouter_key()
