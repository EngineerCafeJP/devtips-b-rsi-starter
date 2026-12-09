"""PowerShell entry-point checks in a disposable clone, without provider calls."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "runners.json"
LOGS = ROOT / "logs"


def run(*args):
    env = {k: v for k, v in os.environ.items() if "API_KEY" not in k.upper()}
    return subprocess.run(
        [os.environ["WORKSHOP_POWERSHELL"], "-NoLogo", "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "eval" / "run_eval.ps1"), *args],
        cwd=ROOT / "demo", env=env, capture_output=True, timeout=30,
        encoding="utf-8", errors="replace", check=False,
    )


def require(result, code, *fragments):
    combined = result.stdout + result.stderr
    if result.returncode != code or any(x not in combined for x in fragments) or "Traceback" in combined:
        raise AssertionError(f"expected {code} and {fragments}: {result.returncode}\n{combined}")


def main():
    original = CONFIG.read_bytes()
    demo = {p.relative_to(ROOT): p.read_bytes() for p in (ROOT / "demo").rglob("*") if p.is_file()}
    old_logs = set(LOGS.glob("*"))
    try:
        configurations = [
            ("{", ("runners.json",)),
            ({"modell": "fixture"}, ("runners.json", "modell")),
            ({"worker": {"modell": "fixture"}}, ("worker", "modell")),
            ({"worker": {"harness": "unknown", "model": "test/model"}}, ("worker.harness",)),
            ({"timeout_seconds": 901}, ("timeout_seconds",)),
        ]
        for harness in ("opencode", "pi", "hermes"):
            role = {"harness": harness, "model": "openrouter/test/model:free"}
            configurations.append(({"worker": role}, ("worker.model", "DEVTIPS_OPENROUTER_API_KEY")))
        for changes, fragments in configurations:
            raw = changes if isinstance(changes, str) else json.dumps(dict(json.loads(original), **changes))
            CONFIG.write_text(raw, encoding="utf-8")
            require(run(), 2, *fragments)
            assert set(LOGS.glob("*")) == old_logs, "Preflight unexpectedly wrote logs"
        CONFIG.write_bytes(original)
        require(run("--replay"), 1, "(1/3)")
        require(run("--demo", "--replay"), 0, "(3/3)")
        for p, original_bytes in demo.items():
            assert (ROOT / p).read_bytes() == original_bytes, f"Demo file changed: {p}"
        summaries = [json.loads(p.read_text(encoding="utf-8"))
                     for p in LOGS.glob("*/summary.json") if p.parent not in old_logs]
        assert len(summaries) == 2 and all(s["counts"]["error"] == 0 for s in summaries)
    finally:
        CONFIG.write_bytes(original)
    print("POWER_SHELL_ENTRY_8_PREFLIGHT_2_REPLAY_OK: no credentials or inference")


if __name__ == "__main__":
    main()
