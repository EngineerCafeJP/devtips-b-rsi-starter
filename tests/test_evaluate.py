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

    def test_go_without_explicit_key_fails_before_inference(self):
        self.config["worker"]["model"] = evaluator.GO_MODEL
        with patch.dict(os.environ, {}, clear=True), patch.object(evaluator, "run_harness") as run:
            with self.assertRaisesRegex(evaluator.EvaluationError, "Goキーが未設定"):
                evaluator.evaluate(self.workspace, config=self.config)
            run.assert_not_called()

    def test_go_preset_changes_both_roles_and_does_not_overwrite_file(self):
        settings = json.dumps(self.config)
        self.write("config/runners.json", settings)
        with patch.object(sys, "argv", ["evaluate.py", "--go"]), patch.object(
            evaluator, "evaluate", return_value={"exit_code": 0}
        ) as evaluate, patch.object(evaluator, "print_summary"):
            self.assertEqual(evaluator.main(), 0)
            passed = evaluate.call_args.kwargs["config"]
            for role in ("worker", "judge"):
                self.assertEqual(passed[role], {"harness": "opencode", "model": evaluator.GO_MODEL})
        self.assertEqual((self.root / "config" / "runners.json").read_text(), settings)

    def test_openrouter_prompt_uses_same_model_for_both_roles(self):
        key = "sk-or-v1-" + ("x" * 40)
        with patch.object(sys.stdin, "isatty", return_value=True), patch(
            "builtins.input", return_value="example/model:free"
        ) as model_input, patch.object(evaluator.getpass, "getpass", return_value=key) as secret_input:
            selected, entered = evaluator.openrouter_interactive_config(self.config)
        self.assertIn("APIキーはここに入力しない", model_input.call_args.args[0])
        self.assertIn("入力は表示されません", secret_input.call_args.args[0])
        self.assertEqual(entered, key)
        for role in ("worker", "judge"):
            self.assertEqual(selected[role], {"harness": "opencode", "model": "openrouter/example/model:free"})
            self.assertNotEqual(selected[role], self.config[role])

    def test_openrouter_does_not_prompt_in_a_pipe(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch.object(
            evaluator.getpass, "getpass"
        ) as prompt:
            with self.assertRaisesRegex(evaluator.EvaluationError, "パイプ"):
                evaluator.openrouter_interactive_config(self.config)
            prompt.assert_not_called()

    def test_openrouter_redacts_the_key_from_output(self):
        key = "sk-or-v1-" + ("x" * 40)
        with patch.dict(os.environ, {"DEVTIPS_OPENROUTER_API_KEY": key}):
            self.assertEqual(evaluator.redact_auth("error " + key), "error [REDACTED]")

    def write(self, path, contents):
        destination = self.root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(contents, encoding="utf-8")

    def install_stub(self):
        self.write(".local-env/bin/opencode", "unused in tests")
        self.write(".local-env/bin/opencode.json", '{"argv": ["bin/opencode"]}')

    def test_runners_json_rejects_unknown_keys_with_location_and_exit_2(self):
        for role, key, message in (
            (None, "timeuot_seconds", "config/runners.json: 未知のキー"),
            ("worker", "modell", "config/runners.json:worker: 未知のキー"),
            ("judge", "models", "config/runners.json:judge: 未知のキー"),
            ("preset", "modell", 'presets["mimo"]: 未知のキー'),
        ):
            with self.subTest(role=role):
                config = json.loads(json.dumps(self.config))
                if role == "preset":
                    config["presets"] = {"mimo": {**config["judge"], key: "DO_NOT_PRINT"}}
                else:
                    target = config if role is None else config[role]
                    target[key] = "DO_NOT_PRINT"
                self.write("config/runners.json", json.dumps(config))
                stderr = io.StringIO()
                with patch.object(sys, "argv", ["run_eval"]), redirect_stderr(stderr):
                    self.assertEqual(evaluator.main(), 2)
                self.assertIn(message, stderr.getvalue())
                self.assertIn(key, stderr.getvalue())
                self.assertNotIn("DO_NOT_PRINT", stderr.getvalue())

    def test_builtin_openrouter_missing_key_fails_before_any_runner(self):
        for role, harness in (("worker", "pi"), ("judge", "opencode"), ("worker", "hermes")):
            with self.subTest(role=role, harness=harness):
                config = json.loads(json.dumps(self.config))
                config[role] = {"harness": harness, "model": "openrouter/test/model:free"}
                self.write("config/runners.json", json.dumps(config))
                stderr = io.StringIO()
                # A non-prefixed shell key is not forwarded by the launcher.
                with (
                    patch.dict(os.environ, {"OPENROUTER_API_KEY": "DO_NOT_PRINT", "DEVTIPS_OPENROUTER_API_KEY": " "}, clear=True),
                    patch.object(sys, "argv", ["run_eval"]),
                    patch.object(evaluator, "run_harness") as call,
                    patch.object(evaluator, "check_harnesses") as check,
                    redirect_stderr(stderr),
                ):
                    self.assertEqual(evaluator.main(), 2)
                call.assert_not_called()
                check.assert_not_called()
                self.assertFalse((self.root / "logs").exists())
                self.assertIn(f"{role}.model", stderr.getvalue())
                self.assertIn("DEVTIPS_OPENROUTER_API_KEY", stderr.getvalue())
                self.assertNotIn("DO_NOT_PRINT", stderr.getvalue())

    def test_openrouter_preflight_recognizes_explicit_endpoint_aliases(self):
        config = self.config
        config["worker"] = {"harness": "pi", "model": "custom/test"}
        self.write(".local-env/config/pi/models.json", json.dumps({"providers": {
            "custom": {"baseUrl": "https://openrouter.ai/api/v1", "apiKey": "$OPENROUTER_API_KEY"},
        }}))
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(evaluator.EvaluationError, "worker.model"):
            evaluator.check_openrouter_key(config)

        config["worker"] = {"harness": "hermes", "model": "custom/test"}
        with (
            patch.dict(os.environ, {"DEVTIPS_HERMES_BASE_URL": "https://openrouter.ai/api/v1"}, clear=True),
            self.assertRaisesRegex(evaluator.EvaluationError, "worker.model"),
        ):
            evaluator.check_openrouter_key(config)
        with patch.dict(os.environ, {"DEVTIPS_HERMES_BASE_URL": "http://127.0.0.1:11434/v1"}, clear=True):
            evaluator.check_openrouter_key(config)

    def test_openrouter_key_preflight_allows_explicit_injection_and_offline_replay(self):
        self.config["worker"]["model"] = "openrouter/test/model:free"
        with patch.dict(os.environ, {"DEVTIPS_OPENROUTER_API_KEY": "test-fixture-key"}, clear=True):
            evaluator.check_openrouter_key(self.config)
        test_trace = {"cases": {"normal": {"worker": WORKER_REPLY, "judge": judgment()}}, "origin": "recorded"}
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(evaluator, "load_replay", return_value=(self.root / "fixture.json", test_trace)),
            patch.object(evaluator, "run_harness") as call,
        ):
            result = evaluator.evaluate(self.workspace, config=self.config, replay=True)
        self.assertEqual(result["exit_code"], 0)
        call.assert_not_called()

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

    def test_windows_dispatch_does_not_start_a_second_shell(self):
        model = "openrouter/vendor/model"
        fixture = self.root / "日本語 space.json"
        self.write("scripts/_harness.py", """
import json
import sys
print(json.dumps({
    "path": sys.argv[0], "arguments": sys.argv[1:], "isolated": sys.flags.isolated,
    "dont_write_bytecode": sys.flags.dont_write_bytecode, "utf8": sys.flags.utf8_mode,
    "response": "日本語の回答",
}, ensure_ascii=False))
""")
        stdout, stderr = evaluator.run_harness(
            "opencode", model, fixture, 15,
            powershell="deliberately-nonexistent-powershell.exe",
        )
        output = json.loads(stdout)
        self.assertEqual(Path(output["path"]).resolve(), (self.root / "scripts" / "_harness.py").resolve())
        self.assertEqual(output["arguments"], ["opencode", "--eval", model, str(fixture.resolve())])
        for flag in ("isolated", "dont_write_bytecode", "utf8"):
            self.assertEqual(output[flag], 1)
        self.assertEqual(output["response"], "日本語の回答")
        self.assertEqual(stderr, "")

    def test_free_quota_and_openrouter_auth_errors_have_different_actionable_messages(self):
        event = {"error": {"type": "provider.free-limit", "status": 429,
                           "message": "provider text must never appear in the summary"}}
        free = evaluator.harness_failure(1, json.dumps(event), "opencode/deepseek-v4.1-flash-free")
        self.assertIn("HTTP 429", free)
        self.assertIn("--replay", free)
        self.assertNotIn(event["error"]["message"], free)

        event["error"].update(type="provider.auth", status=401, message="User not found")
        unauthorized = evaluator.harness_failure(1, json.dumps(event), "openrouter/deepseek/deepseek-v4.1-flash")
        self.assertIn("HTTP 401", unauthorized)
        self.assertIn("認証", unauthorized)
        self.assertNotIn("--replay", unauthorized)
        self.assertNotIn("User not found", unauthorized)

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
