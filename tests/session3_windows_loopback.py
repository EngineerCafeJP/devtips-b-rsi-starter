"""Native OpenCode/Pi smoke against a loopback fixture, never OpenRouter."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import threading

root = Path.cwd()
engine = runpy.run_path(str(root / "eval" / "evaluate.py"))
context, cases, _ = engine["load_scope"](root / "demo")
recording = json.loads((root / "demo" / "sample_logs" / "demo.json").read_text(encoding="utf-8"))
roles = ("worker", "judge")
models = {role: "fixture-" + role for role in roles}
cases_by_request = {}
for case in cases:
    traces = recording["cases"][case["id"]]
    worker_answer = traces["worker"].rstrip("\n") + "\n"
    prompts = {
        "worker": engine["worker_prompt"](context, case),
        "judge": engine["judge_prompt"](context, case, worker_answer),
    }
    for role in roles:
        cases_by_request[(models[role], prompts[role].strip())] = (
            (case["id"], role), traces[role],
        )

received = []
worker_harness = "opencode"


class Loopback(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        model = request.get("model")
        content = next(message for message in reversed(request["messages"]) if message["role"] == "user")["content"]
        if isinstance(content, list):
            content = "".join(part["text"] for part in content if part["type"] == "text")
        # Pi serializes an @file with path metadata around the original prompt.
        # Match only complete known fixture prompts, not account/provider data.
        content = content.replace("\r\n", "\n").strip()
        matches = [reply for (route, prompt), reply in cases_by_request.items()
                   if model == route and (
                       content == prompt or (worker_harness == "pi" and model == models["worker"] and prompt in content)
                   )]
        label, answer = matches[0] if len(matches) == 1 else (None, "Fixture verification.")
        if label:
            received.append(label)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for delta, finish in (({"role": "assistant", "content": answer}, None), ({}, "stop")):
            chunk = {
                "id": "chatcmpl-workshop-loopback",
                "created": 1796618100,
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *_):
        pass


with ThreadingHTTPServer(("127.0.0.1", 0), Loopback) as server:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = "local"
        local_config = root / ".local-env" / "config" / "opencode" / "opencode.json"
        original_oc = local_config.read_bytes() if local_config.exists() else None
        local_config.parent.mkdir(parents=True, exist_ok=True)
        local_config.write_text(json.dumps({
            "model": f"{provider}/{models['worker']}",
            "providers": {provider: {
                "name": "Local fixed-response fixture",
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"},
                "models": {model: {
                    "modelID": model,
                    "capabilities": {"tools": False, "input": ["text"], "output": ["text"]},
                    "limit": {"context": 32768, "output": 8192},
                } for model in models.values()},
            }},
            "policies": [
                {"action": "provider.use", "resource": "*", "effect": "deny"},
                {"action": "provider.use", "resource": provider, "effect": "allow"},
            ],
        }), encoding="utf-8")
        pi_config = root / ".local-env" / "config" / "pi" / "models.json"
        original_pi = pi_config.read_bytes() if pi_config.exists() else None
        pi_config.parent.mkdir(parents=True, exist_ok=True)
        pi_config.write_text(json.dumps({"providers": {provider: {
            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
            "api": "openai-completions",
            "apiKey": "loopback-fixture-only",
            "models": [{"id": models["worker"], "name": "Local fixed-response fixture",
                        "reasoning": False, "contextWindow": 16384, "maxTokens": 4096,
                        "input": ["text"], "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}],
        }}}), encoding="utf-8")
        runner_file = root / "config" / "runners.json"
        original = runner_file.read_bytes()
        try:
            config = json.loads(original)
            for role in roles:
                config[role]["model"] = f"{provider}/{models[role]}"
            config["timeout_seconds"] = 45
            runner_file.write_text(json.dumps(config), encoding="utf-8")
            shell = shutil.which(os.environ.get("WORKSHOP_POWERSHELL", "pwsh"))
            assert shell, "PowerShell not found"
            for worker_harness in ("opencode", "pi"):
                received.clear()
                config["worker"]["harness"] = worker_harness
                runner_file.write_text(json.dumps(config), encoding="utf-8")
                completed = subprocess.run(
                    [shell, "-NoLogo", "-NoProfile", "-File", str(root / "eval" / "run_eval.ps1"), "--demo"],
                    cwd=root / "workspace", timeout=180, check=False,
                )
                assert completed.returncode == 0, f"run_eval.ps1 exit={completed.returncode}"
                log_dir = max((root / "logs").glob("*/summary.json")).parent
                summary = json.loads((log_dir / "summary.json").read_text(encoding="utf-8"))
                assert summary["counts"] == {"pass": 3, "fail": 0, "error": 0, "total": 3}, summary["counts"]
                assert summary["mode"] == "live", summary["mode"]
                expected = {(case["id"], role) for case in cases for role in roles}
                assert set(received) == expected, received
                session_ids = set()
                for case_id, role in received:
                    output = (log_dir / case_id / f"{role}.stderr.txt").read_text(encoding="utf-8")
                    events = (json.loads(line) for line in output.splitlines() if line.startswith('{"type": "runner_session"'))
                    session_ids.update(event["session_id"] for event in events)
                if worker_harness == "opencode":
                    assert len(session_ids) == 6, len(session_ids)
                print(
                    f"Windows fixture E2E ({worker_harness}): run_eval.ps1 exit={completed.returncode}, 3/3 PASS, "
                    f"requests={len(received)}, unique_sessions={len(session_ids)}, "
                    f"source=localhost fixed recorded responses | {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
                    flush=True,
                )
        finally:
            runner_file.write_bytes(original)
            for destination, previous in ((local_config, original_oc), (pi_config, original_pi)):
                if previous is None:
                    destination.unlink(missing_ok=True)
                else:
                    destination.write_bytes(previous)
    finally:
        server.shutdown()
        thread.join(timeout=5)
