"""Deterministic evaluator failure scenarios; no provider receives requests."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import evaluate as evaluator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from _harness import use_opencode_guard
from _harness_session import eval_arguments


class Session3Failures(unittest.TestCase):
    def test_mixed_harness_permissions_do_not_allow_write_or_shell(self):
        root = Path(__file__).resolve().parents[1]
        env = {}
        use_opencode_guard(root, env, evaluate=True)
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(config["permissions"][0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertEqual({row["action"] for row in config["permissions"] if row["effect"] == "allow"},
                         {"read", "todowrite"})
        self.assertTrue(all(":" in row["resource"] for row in config["policies"][-2:]))
        flags = eval_arguments(root, "pi", "--eval", "fixture", "model", root, {})
        for flag in ("--no-tools", "--no-mcp", "--no-extensions", "--no-skills", "--no-context-files"):
            self.assertIn(flag, flags)

    def test_synthetic_provider_failure_details(self):
        for kind, status in (("provider.unauthorized", 401), ("provider.free-limit", 429),
                             ("provider.no-route", 503)):
            with self.subTest(kind=kind):
                event = json.dumps({"error": {"type": kind, "status": status}})
                message = evaluator.harness_failure(1, event, "openrouter/example/model")
                self.assertIn(kind, message)
                self.assertIn(f"HTTP {status}", message)

    def test_synthetic_middle_timeout_keeps_every_case_and_summary(self):
        source = Path(__file__).resolve().parents[1] / "demo"
        trace = json.loads((source / "sample_logs/demo.json").read_text(encoding="utf-8"))["cases"]
        config = {
            "worker": {"harness": "pi", "model": "fixture/worker"},
            "judge": {"harness": "opencode", "model": "fixture/judge"},
            "timeout_seconds": 1,
        }
        import shutil
        with tempfile.TemporaryDirectory(prefix="検証 Session 3 ") as tmp:
            root = Path(tmp).resolve()
            demo = shutil.copytree(source, root / "demo")
            before = {p: p.read_bytes() for p in demo.rglob("*") if p.is_file()}

            def reply(harness, _model, prompt_path, _timeout, **_kwargs):
                case = prompt_path.parent.name
                if case == "02_ambiguous":
                    raise evaluator.HarnessError("synthetic timeout", "", "")
                role = "worker" if harness == "pi" else "judge"
                return trace[case][role], ""

            with patch.object(evaluator, "ROOT", root), patch.object(evaluator, "check_harnesses"), \
                 patch.object(evaluator, "run_harness", side_effect=reply) as call:
                summary = evaluator.evaluate(demo, config=config)
            self.assertEqual(summary["exit_code"], 2)
            self.assertEqual(summary["counts"], {"pass": 2, "fail": 0, "error": 1, "total": 3})
            self.assertEqual(call.call_count, 5)  # no Judge after Worker errors
            log = Path(summary["log_dir"])
            for row in summary["cases"]:
                item = json.loads((log / row["id"] / "result.json").read_text(encoding="utf-8"))
                self.assertEqual(item, row)
            self.assertEqual(json.loads((log / "summary.json").read_text(encoding="utf-8")), summary)
            self.assertEqual({p: p.read_bytes() for p in demo.rglob("*") if p.is_file()}, before)
