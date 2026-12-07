from pathlib import Path
import sys
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from _harness_session import eval_arguments


class HermesEndpointTests(unittest.TestCase):
    def arguments(self, provider="custom", env=None, harness="hermes"):
        root = Path(__file__).resolve().parents[1]
        return eval_arguments(root, harness, "--eval", provider, "demo-model", root, env if env is not None else {})

    def test_explicit_endpoint_is_passed_as_one_argument_in_safe_mode(self):
        urls = (
            "http://localhost:11434/v1",
            "http://127.0.0.1:11434/v1",
            "http://[::1]:11434/v1",
            "https://models.example.test/openai/v1",
        )
        for url in urls:
            with self.subTest(url=url), patch.dict("os.environ", {"DEVTIPS_HERMES_BASE_URL": url}, clear=True):
                arguments = self.arguments()
                self.assertIn("--safe-mode", arguments)
                self.assertEqual(arguments[arguments.index("--base-url") + 1], url)
                self.assertEqual(arguments[arguments.index("--toolsets") + 1], "bot_room")

    def test_unsafe_and_malformed_urls_are_rejected_without_echoing_credentials(self):
        urls = (
            "",
            " http://localhost:11434/v1",
            "http://localhost:11434/v1\n",
            "http://localhost:11434/v1?",
            "https://models.example.test/v1#",
            "https://name:TEST-SECRET@models.example.test/v1",
            "http://localhost:99999/v1",
            "http://localhost:0/v1",
            "http://localhost:/v1",
            "http://localhost:abc/v1",
            "http://[::1]example.test:11434/v1",
            "http://[::1%lo0]:11434/v1",
            "http://127.0.0.1\\example.test/v1",
            "http://models.example.test/v1",
            "https://models%2eexample.test/v1",
            "file:///tmp/model",
            "--unsafe-option",
        )
        for url in urls:
            with self.subTest(url=url), patch.dict("os.environ", {"DEVTIPS_HERMES_BASE_URL": url}, clear=True):
                with self.assertRaisesRegex(ValueError, "DEVTIPS_HERMES_BASE_URL") as caught:
                    self.arguments()
                self.assertNotIn("TEST-SECRET", str(caught.exception))

    def test_explicit_endpoint_rejects_named_providers_and_drops_provider_keys(self):
        with patch.dict("os.environ", {"DEVTIPS_HERMES_BASE_URL": "http://127.0.0.1:11434/v1"}, clear=True):
            with self.assertRaisesRegex(ValueError, "custom/"):
                self.arguments(provider="openai")

            env = {"OPENAI_API_KEY": "TEST-SECRET", "HERMES_HOME": "isolated-home"}
            self.assertIn("--base-url", self.arguments(env=env))
            self.assertEqual(env, {"HERMES_HOME": "isolated-home"})

    def test_ambient_endpoint_is_ignored_without_explicit_opt_in(self):
        with patch.dict("os.environ", {"OPENAI_BASE_URL": "http://localhost:11434/v1"}, clear=True):
            env = {"OPENAI_API_KEY": "TEST-SECRET"}
            arguments = self.arguments(provider="openai", env=env)
            self.assertIn("--safe-mode", arguments)
            self.assertNotIn("--base-url", arguments)
            self.assertEqual(env, {"OPENAI_API_KEY": "TEST-SECRET"})

    def test_other_harness_ignores_hermes_endpoint(self):
        with patch.dict("os.environ", {"DEVTIPS_HERMES_BASE_URL": "invalid"}, clear=True):
            self.assertNotIn("--base-url", self.arguments(provider="local", harness="pi"))
