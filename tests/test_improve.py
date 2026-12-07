from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import improve


CASE_IDS = ("normal", "ambiguous", "approval")
SKILL_HEADER = b"---\nname: domain-check\ndescription: Guide for sample data.\n---\n"
CONFIG = {"worker": {"harness": "opencode", "model": "test-model"}, "timeout_seconds": 1}


class ImproveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = self.root / "workspace"
        self.rules = "AGENTS.md"
        self.skill = "skills/domain-check/SKILL.md"
        self.original = {
            self.rules: b"Reply concisely.\n",
            self.skill: SKILL_HEADER + b"Use the supplied data.\n",
            "eval/rubric.md": b"Require supporting evidence.\n",
        }
        for case_id in CASE_IDS:
            self.original[f"eval/cases/{case_id}.json"] = json.dumps({"id": case_id}).encode()
        improve.save_snapshot(self.workspace, self.original)
        self.scores = []
        self.proposals = []
        self.log_counter = 0
        mocks = patch.multiple(
            improve,
            ROOT=self.root,
            WORKSPACE=self.workspace,
            repository_config=lambda: CONFIG,
            evaluate=self.evaluate,
            run_harness=self.run_harness,
            new_log_dir=self.new_log_dir,
        )
        mocks.start()
        self.addCleanup(mocks.stop)
        capture = redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def new_log_dir(self):
        self.log_counter += 1
        log = self.root / "logs" / f"proposal-{self.log_counter}"
        log.mkdir(parents=True)
        return log

    def evaluate(self, scope, *, config):
        self.assertEqual(config, CONFIG)
        self.assertEqual((scope / "eval/rubric.md").read_bytes(), self.original["eval/rubric.md"])
        passed = set(self.scores.pop(0))
        return {
            "cases": [{"id": case, "verdict": "PASS" if case in passed else "FAIL"} for case in CASE_IDS],
            "counts": {"total": len(CASE_IDS)},
            "exit_code": int(passed != set(CASE_IDS)),
            "log_dir": scope,
        }

    def run_harness(self, harness, model, prompt_path, timeout):
        self.assertTrue(prompt_path.is_relative_to(self.root / "logs"))
        return json.dumps({"markdown": self.proposals.pop(0)}), ""

    def test_accepts_only_strict_superset_without_editing_workspace(self):
        self.proposals = ["Loses normal.", "Adds ambiguous.", "Same scores."]
        self.scores = [("normal",), ("ambiguous", "approval"), ("normal", "ambiguous"), ("normal", "ambiguous")]

        self.assertEqual(improve.improve(3, self.rules, False), 1)

        accepted = list(self.root.glob(".local-env/improvements/run-*/accepted/AGENTS.md"))
        self.assertEqual([path.read_bytes() for path in accepted], [b"Adds ambiguous.\n"])
        self.assertEqual(improve.snapshot(), self.original)
        self.assertEqual(self.scores, [])

    def test_apply_changes_only_target(self):
        self.proposals = ["Ask for missing details."]
        self.scores = [("normal",), ("normal", "ambiguous")]

        improve.improve(1, self.rules, True)

        expected = {**self.original, self.rules: b"Ask for missing details.\n"}
        self.assertEqual(improve.snapshot(), expected)

    def test_skill_rejects_missing_or_changed_yaml(self):
        bad_skills = ("Check the source.", SKILL_HEADER.decode().replace("domain-check", "other-skill"))
        for proposal in bad_skills:
            with self.subTest(proposal=proposal):
                self.proposals = [proposal]
                self.scores = [("normal",)]
                with self.assertRaisesRegex(improve.EvaluationError, "YAML"):
                    improve.improve(1, self.skill, True)
                self.assertEqual(improve.snapshot(), self.original)

    def test_skill_applies_body_only_with_yaml_preserved(self):
        replacement = SKILL_HEADER + b"Ask for missing details.\n"
        self.proposals = [replacement.decode()]
        self.scores = [("normal",), ("normal", "ambiguous")]

        improve.improve(1, self.skill, True)

        expected = {**self.original, self.skill: replacement}
        self.assertEqual(improve.snapshot(), expected)
