"""Real harmless subprocesses exercise evaluator capture on Unix and Windows."""

import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import evaluate as evaluator
import _bounded_output


class Session3Timeout(unittest.TestCase):
    def run_fixture(self, script, *, timeout):
        popen = subprocess.Popen

        def actual_process(command, **kwargs):
            # Substitute only the model executable, not the real Windows
            # taskkill helper, pipe options, timer, or collector.
            if str(command[0]).lower().endswith("taskkill.exe"):
                return popen(command, **kwargs)
            return popen([sys.executable, "-c", script], **kwargs)

        with patch.object(subprocess, "Popen", side_effect=actual_process):
            return evaluator.run_harness("opencode", "fixture/process", Path("fixture.txt"), timeout,
                                         powershell=sys.executable if os.name == "nt" else None)

    def test_timeout_with_detached_pipe_inheritance_preserves_safe_output(self):
        descendant = "import time; time.sleep(8)"
        bridge = (
            "import os, subprocess, sys\n"
            "flags = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} "
            "if os.name == 'nt' else {'start_new_session': True}\n"
            f"subprocess.Popen([sys.executable, '-c', {descendant!r}], stdout=sys.stdout, stderr=sys.stderr, **flags)\n"
            "print('detached-ready', flush=True)\n"
        )
        parent = (
            "import os, subprocess, sys, time\n"
            "os.write(1, 'capture-日本語\\n'.encode('utf-8'))\n"
            "print('private='+os.environ['DEVTIPS_OPENROUTER_API_KEY'], file=sys.stderr, flush=True)\n"
            f"subprocess.run([sys.executable, '-c', {bridge!r}], check=True)\n"
            "time.sleep(10)\n"
        )
        started = time.monotonic()
        with patch.dict(os.environ, {"DEVTIPS_OPENROUTER_API_KEY": "fixture-private-token"}):
            with self.assertRaisesRegex(evaluator.HarnessError, "タイムアウト") as caught:
                self.run_fixture(parent, timeout=2)
        self.assertLess(time.monotonic() - started, 7)
        self.assertIn("capture-日本語", caught.exception.stdout)
        self.assertIn("detached-ready", caught.exception.stdout)
        self.assertIn("private=[REDACTED]", caught.exception.stderr)
        self.assertNotIn("fixture-private-token", caught.exception.stderr)

    def test_real_output_limit_is_error_not_a_truncated_pass(self):
        script = "import os; os.write(1, b'VERDICT: PASS\\n' + b'x' * 2048)"
        with patch.object(_bounded_output, "STREAM_BYTES", 128):
            with self.assertRaisesRegex(evaluator.HarnessError, "出力が上限") as caught:
                self.run_fixture(script, timeout=5)
        self.assertIn("VERDICT: PASS", caught.exception.stdout)
        self.assertLessEqual(len(caught.exception.stdout.encode("utf-8")), 128)
