"""Check that built-in Pi never sees stale configuration in its profile."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from _harness_session import eval_arguments


class PiOpenRouterProfileTests(unittest.TestCase):
    def test_builtin_openrouter_gets_only_the_explicit_key_and_an_empty_profile(self):
        key = "synthetic-current-key"
        with tempfile.TemporaryDirectory(prefix="検証 Pi ") as tmp:
            root = Path(tmp)
            old = root / "saved-pi"
            old.mkdir()
            paths = {
                "auth.json": {"openrouter": {"type": "api_key", "key": "synthetic-stale-auth"}},
                "models.json": {"providers": {"openrouter": {
                    "baseUrl": "https://example.invalid/", "apiKey": "synthetic-stale-model"
                }}},
            }
            for name, data in paths.items():
                (old / name).write_text(json.dumps(data), encoding="utf-8")
            session = root / "session sandbox"
            session.mkdir()
            env = {"PI_CODING_AGENT_DIR": str(old), "OPENROUTER_API_KEY": key}
            argv = eval_arguments(root, "pi", "--eval", "openrouter", "example/model:free", session, env)
            self.assertEqual(Path(env["PI_CODING_AGENT_DIR"]).parent, session)
            self.assertEqual(list(Path(env["PI_CODING_AGENT_DIR"]).iterdir()), [])
            self.assertEqual(env["OPENROUTER_API_KEY"], key)
            self.assertNotIn(key, " ".join(argv))
            self.assertIn("openrouter/example/model:free", argv)
            for name, data in paths.items():
                self.assertEqual(json.loads((old / name).read_text(encoding="utf-8")), data)

    def test_missing_key_stops_and_custom_provider_keeps_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {"PI_CODING_AGENT_DIR": str(root / "existing")}
            with self.assertRaisesRegex(ValueError, "DEVTIPS_OPENROUTER_API_KEY"):
                eval_arguments(root, "pi", "--eval", "openrouter", "example/model", root, env)
            self.assertFalse((root / "pi-agent").exists())
            argv = eval_arguments(root, "pi", "--eval", "local", "example", root, env)
            self.assertEqual(env["PI_CODING_AGENT_DIR"], str(root / "existing"))
            self.assertIn("local/example", argv)
