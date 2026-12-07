from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import evaluate as evaluator


CASE = {
    "id": "normal",
    "input": "Battery reports 90%.",
    "background": "Check the display first.",
    "expectations": [],
    "prohibited": [],
}
WORKER_REPLY = "The battery reports 90%."


def judgment(*, worker_quote=WORKER_REPLY, passed=True):
    evidence = {
        "pass": passed,
        "source_quote": CASE["input"],
        "worker_quote": worker_quote,
        "reason": "The result reflects the supplied reading.",
    }
    details = {"criteria": {key: evidence for key in evaluator.CRITERIA}, "hint": "Check a shorter quote."}
    return f"VERDICT: {'PASS' if passed else 'FAIL'}\n" + json.dumps(details)


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = self.root / "workspace"
        self.config = {
            "worker": {"harness": "opencode", "model": "test/worker"},
            "judge": {"harness": "opencode", "model": "test/judge"},
            "timeout_seconds": 1,
        }
        self.write("workspace/AGENTS.md", "Check the source.")
        self.write("workspace/skills/domain-check/SKILL.md", "Use the supplied reading.")
        self.write("workspace/eval/rubric.md", "Require source quotes.")
        self.write("workspace/eval/cases/normal.json", json.dumps(CASE))
        root = patch.object(evaluator, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def write(self, path, contents):
        destination = self.root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(contents, encoding="utf-8")

    def install_stub(self):
        self.write(".local-env/bin/opencode", "unused in tests")
        self.write(".local-env/bin/opencode.json", '{"argv": ["bin/opencode"]}')

    def test_missing_agents_warns_once_and_uses_empty_rules(self):
        self.install_stub()
        (self.workspace / "AGENTS.md").unlink()
        stderr = io.StringIO()
        with redirect_stderr(stderr), patch.object(
            evaluator, "run_harness", side_effect=[(WORKER_REPLY, ""), (judgment(), "")],
        ) as call:
            result = evaluator.evaluate(self.workspace, config=self.config)

        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(stderr.getvalue().count("警告:"), 1)
        self.assertIn("AGENTS.md がありません", stderr.getvalue())
        self.assertIn("【担当方針】\n\n【参照手順】", call.call_args_list[0].args[2].read_text(encoding="utf-8"))

    def test_missing_harness_prevents_worker_and_lists_setup_for_the_platform(self):
        self.install_stub()
        self.config["judge"] = {"harness": "pi", "model": "test/judge"}
        setup = r".\scripts\setup.ps1" if os.name == "nt" else "./scripts/setup.sh"
        with patch.object(evaluator, "run_harness") as call:
            for command, shell in ((setup, None), (r".\scripts\setup.ps1", "pwsh")):
                with self.subTest(command=command, shell=shell):
                    with self.assertRaisesRegex(evaluator.EvaluationError, re.escape(f"{command} --with pi")):
                        evaluator.evaluate(self.workspace, config=self.config, powershell=shell)
        call.assert_not_called()
        self.assertFalse((self.root / "logs").exists())

    def test_model_not_found_reports_configured_id_without_provider_message(self):
        service_error = json.dumps({"error": {"type": "provider.no-route", "message": "SECRET-FIXTURE"}})
        pi_error = 'Error: Model "test/missing" not found. Use --list-models to see available models.'
        for stderr in (service_error, pi_error):
            with self.subTest(stderr=stderr):
                message = evaluator.harness_failure(1, stderr, "test/missing")
                self.assertIn("test/missing", message)
                self.assertIn("見つかりません", message)
                self.assertNotIn("SECRET-FIXTURE", message)

    def test_judge_retries_format_or_quote_error_with_fixed_worker_and_same_model(self):
        self.install_stub()
        invalid_judgments = ("RAW-JUDGE-FIXTURE", judgment(worker_quote="RAW-JUDGE-FIXTURE"))
        for initial in invalid_judgments:
            with self.subTest(initial=initial), patch.object(
                evaluator, "run_harness", side_effect=[(WORKER_REPLY, ""), (initial, ""), (judgment(), "")],
            ) as call:
                result = evaluator.evaluate(self.workspace, config=self.config)
                row = result["cases"][0]
                self.assertEqual((row["verdict"], result["exit_code"]), ("PASS", 0))
                self.assertEqual([args.args[1] for args in call.call_args_list], ["test/worker", "test/judge", "test/judge"])
                first_prompt = call.call_args_list[1].args[2]
                retry_prompt = call.call_args_list[2].args[2]
                self.assertEqual(first_prompt.name, "judge.prompt.txt")
                self.assertEqual(retry_prompt.name, "judge.retry.prompt.txt")
                prompt = retry_prompt.read_text(encoding="utf-8")
                self.assertIn(WORKER_REPLY, prompt)
                self.assertIn(row["judge_retry_reason"], prompt)
                self.assertNotIn("RAW-JUDGE-FIXTURE", prompt)
                self.assertEqual((first_prompt.parent / "judge.stdout.txt").read_text(encoding="utf-8"), initial)
                self.assertEqual((first_prompt.parent / "judge.retry.stdout.txt").read_text(encoding="utf-8"), judgment())

    def test_judge_retry_is_bounded_and_never_weakens_quote_validation(self):
        self.install_stub()
        invalid = judgment(worker_quote="Quote does not occur in the reply.")
        with patch.object(evaluator, "run_harness", side_effect=[(WORKER_REPLY, ""), (invalid, ""), (invalid, "")]) as call:
            result = evaluator.evaluate(self.workspace, config=self.config)

        self.assertEqual(call.call_count, 3)
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["cases"][0]["verdict"], "ERROR")
        self.assertIn("引用が実行役の原文と一致しません", result["cases"][0]["error"])

    def test_valid_fail_and_runtime_error_do_not_retry(self):
        self.install_stub()
        for reply, expected in (((judgment(passed=False), ""), "FAIL"), (evaluator.HarnessError("タイムアウト"), "ERROR")):
            with self.subTest(expected=expected), patch.object(
                evaluator, "run_harness", side_effect=[(WORKER_REPLY, ""), reply],
            ) as call:
                result = evaluator.evaluate(self.workspace, config=self.config)
                self.assertEqual(result["cases"][0]["verdict"], expected)
                self.assertNotIn("judge_retry_reason", result["cases"][0])
                self.assertEqual(call.call_count, 2)

    def test_replay_neither_requires_installation_nor_retries_invalid_judgment(self):
        _, _, hashes = evaluator.load_scope(self.workspace)
        self.write("demo/sample_logs/normal.json", json.dumps({
            "hashes": hashes,
            "origin": "simulated",
            "cases": {"normal": {"worker": WORKER_REPLY, "judge": "Invalid captured judgment."}},
        }))
        with patch.object(evaluator, "run_harness") as call:
            result = evaluator.evaluate(self.workspace, config=self.config, replay=True)
        call.assert_not_called()
        self.assertEqual(result["cases"][0]["verdict"], "ERROR")
        self.assertNotIn("judge_retry_reason", result["cases"][0])


if __name__ == "__main__":
    unittest.main()
