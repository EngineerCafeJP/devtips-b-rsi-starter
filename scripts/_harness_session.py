"""Version-pinned interactive commands and one-shot event adapters."""

from __future__ import annotations

from ipaddress import ip_address
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from _harness import (
    OPENCODE_EVAL_INPUT, PROVIDER_KEYS, build_command, isolate_openrouter_auth, use_opencode_guard,
)

from _opencode_go import copy_session_login, go_key
from _pi_openrouter import use_explicit_openrouter_profile

PI_RESTRICTIONS = [
    "--no-tools", "--no-extensions", "--no-mcp", "--no-skills",
    "--no-context-files", "--no-prompt-templates", "--no-themes", "--no-approve",
]
DSH_DISABLED_ROWS = (
    "session-log-deepseek", "session-telemetry-otel", "session-title-llm",
    "agent-instructions", "skill-filesystem", "web-search-deepseek",
    "tool-web", "tool-bash", "tool-pwsh", "tool-fs", "tool-fs-search",
    "tool-skill", "tool-jobs", "tool-todo", "tool-goal", "tool-working-directory",
    "tool-agent-team", "tool-subagent", "tool-subagent-fork", "tool-subagent-control",
    "tool-workflow",
)


def hermes_endpoint_arguments(provider: str, env: dict[str, str]) -> list[str]:
    endpoint = os.environ.get("DEVTIPS_HERMES_BASE_URL")
    if endpoint is None:
        return []
    if provider != "custom":
        raise ValueError("DEVTIPS_HERMES_BASE_URL を使う場合、Hermes のモデルを custom/<model> で指定してください。")

    invalid = (
        "DEVTIPS_HERMES_BASE_URL は HTTPS またはループバックの HTTP URL で指定してください。"
        "認証情報・クエリ・フラグメントは使用できません。"
    )
    if not re.fullmatch(r"[!-~]+", endpoint) or any(char in endpoint for char in "\\?#"):
        raise ValueError(invalid)
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        raise ValueError(invalid) from None

    # The complete authority must match the hostname and port parsed above.
    # This excludes credentials, extra text after IPv6 brackets and empty ports.
    authority = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        authority += f":{port}"
    if not hostname or "%" in hostname or port == 0 or parsed.netloc.lower() != authority:
        raise ValueError(invalid)

    try:
        loopback = ip_address(hostname).is_loopback
    except ValueError:
        if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in hostname.split(".")):
            raise ValueError(invalid) from None
        loopback = hostname == "localhost"
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
        raise ValueError(invalid)

    # A custom endpoint must not receive credentials selected for a named provider.
    for key in PROVIDER_KEYS:
        env.pop(key, None)
    return ["--base-url", endpoint]


def interactive(root: Path, harness: str, entry: list[str], env: dict[str, str]) -> int:
    if harness == "opencode":
        use_opencode_guard(root, env, evaluate=False)
        args = []
    elif harness == "pi":
        args = PI_RESTRICTIONS
    elif harness == "hermes":
        # bot_room is the pinned release's empty built-in toolset.
        args = ["chat", "--toolsets", "bot_room", "--ignore-rules"]
    else:
        raise ValueError("DSH は --eval <provider/model> <入力ファイル> で実行してください。")
    return subprocess.call(build_command(harness, entry, args), cwd=root, env=env)


def eval_arguments(
    root: Path, harness: str, mode: str, provider: str, model: str,
    sandbox: Path, env: dict[str, str],
) -> list[str]:
    model_ref = f"{provider}/{model}"
    if harness == "opencode":
        use_opencode_guard(root, env, evaluate=mode == "--eval")
        if provider == "opencode-go":
            key = go_key(root)
            if key:
                env["OPENCODE_API_KEY"] = key
            else:
                copy_session_login(root, env, sandbox)
        if provider == "openrouter":
            isolate_openrouter_auth(env, sandbox)
        else:
            env["OPENCODE_DB"] = str(sandbox / "opencode.db")
        return ["run", "--model", model_ref, "--format", "json", "--thinking"]
    if harness == "pi":
        use_explicit_openrouter_profile(provider, sandbox, env)
        return ["--mode", "json", "--no-session", "--model", model_ref, *PI_RESTRICTIONS]
    if harness == "hermes":
        return [
            "chat", "--oneshot", "--query-file", "-", "--safe-mode",
            "--provider", provider, "--model", model, *hermes_endpoint_arguments(provider, env),
            "--toolsets", "bot_room",
            "--format", "stream-json",
        ]

    patch = sandbox / "headless.json"
    patch.write_text(json.dumps([
        {"id": "agent-default-model", "config": {"provider": provider, "model": model}},
        *({"id": row, "disabled": True} for row in DSH_DISABLED_ROWS),
    ]), encoding="utf-8")
    env.update(DSH_TELEMETRY_DISABLED="1", DSH_PERMISSION_MODE="read-only")
    return [
        "--profile", "headless", "--patch", str(patch), "--json",
        "--permission-mode", "read-only", "--approval-policy", "never", "-",
    ]


def emit_stderr(value: str | dict) -> None:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    sys.stderr.buffer.write((text.rstrip("\n") + "\n").encode("utf-8", "replace"))


def parse_events(stdout: bytes) -> list[dict]:
    events = []
    for line in stdout.decode("utf-8", "replace").split("\n"):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            emit_stderr(line)
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def emit_session(events: list[dict], harness: str) -> None:
    for event in events:
        session_id = event.get("sessionID") or event.get("sessionId") or event.get("session_id")
        if not session_id and event.get("type") == "session":
            session_id = event.get("id")
        if session_id:
            emit_stderr({"type": "runner_session", "harness": harness, "session_id": session_id})
            return


def append_guard_denials(root: Path, directory: Path, events: list[dict]) -> None:
    records = []
    for event in events:
        if event.get("type") != "tool_use":
            continue
        part = event.get("part", {})
        state = part.get("state", {})
        error = state.get("error", "")
        if not isinstance(error, str):
            continue
        denied_action = re.fullmatch(r"Permission denied: ([a-zA-Z0-9_-]+)", error)
        if not denied_action and not error.startswith("Blocked by configuration policy"):
            continue
        tool = part.get("tool", "")
        session_id = event.get("sessionID", "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", tool) or not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", session_id):
            continue
        record = {
            "type": "permission.rejected", "timestamp": event.get("timestamp"),
            "session_id": session_id, "tool": tool,
            "action": denied_action.group(1) if denied_action else "configuration_policy",
        }
        raw_path = state.get("input", {}).get("path")
        if isinstance(raw_path, str):
            target = (root / raw_path).resolve()
            record["path"] = target.relative_to(root).as_posix()[:512] if target.is_relative_to(root) else "<outside-repo>"
        records.append((json.dumps(record, ensure_ascii=True) + "\n").encode("ascii"))
    if not records:
        return

    # Trust only a regular, singly-linked file in the validated log directory.
    ledger = directory / "guard-ledger.jsonl"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    if directory.resolve(strict=True) != directory or ledger.is_symlink():
        raise ValueError("権限ログにリンクを利用できません。")
    descriptor = os.open(ledger, flags, 0o600)
    try:
        handle, target = os.fstat(descriptor), ledger.lstat()
        if not stat.S_ISREG(target.st_mode) or handle.st_nlink != 1 or not os.path.samestat(handle, target):
            raise ValueError("権限ログはリンクされていない通常のファイルである必要があります。")
        for record in records:
            if os.write(descriptor, record) != len(record):
                raise OSError("権限ログを最後まで書き込めませんでした。")
    finally:
        os.close(descriptor)


def opencode_answer(events: list[dict]) -> str:
    parts: list[str] = []
    error_found = False
    for event in events:
        kind = event.get("type")
        if kind == "text":
            parts.append(event.get("part", {}).get("text", ""))
        elif kind in {"reasoning", "tool_use", "step_finish", "error"}:
            emit_stderr(event)
            error_found |= kind == "error"
    return "" if error_found else "".join(parts)


def pi_answer(events: list[dict]) -> str:
    final: dict = {}
    for event in events:
        message = event.get("message", {})
        if event.get("type") == "message_end" and message.get("role") == "assistant":
            final = message
        elif event.get("type") in {"tool_execution_start", "tool_execution_end"}:
            emit_stderr(event)
    if final.get("stopReason") in {"aborted", "error"}:
        emit_stderr(final.get("errorMessage") or "Pi が応答を中断しました。")
        return ""
    parts = []
    for block in final.get("content", []):
        if block.get("type") == "text":
            parts.append(block["text"])
        elif block.get("type") == "thinking":
            emit_stderr({"type": "thinking", "text": block.get("thinking", "")})
    return "\n".join(parts)


def terminal_answer(events: list[dict], harness: str) -> str:
    terminal_kind = "result" if harness == "hermes" else "final"
    terminal_event: dict = {}
    for event in events:
        kind = event.get("type")
        if kind == terminal_kind:
            terminal_event = event
        elif kind not in {"text", "session", "system"}:
            emit_stderr(event)
    if terminal_event.get("error") or terminal_event.get("exit_code", 0) != 0:
        emit_stderr(terminal_event)
        return ""
    return terminal_event.get("text", "")


def run_prompt(
    root: Path, harness: str, entry: list[str], env: dict[str, str], mode: str,
    provider: str, model: str, prompt: bytes, log_directory: Path,
) -> int:
    with tempfile.TemporaryDirectory(prefix="session-", dir=env["TMPDIR"]) as session:
        sandbox = Path(session)
        options = eval_arguments(root, harness, mode, provider, model, sandbox, env)
        if harness == "opencode" and mode == "--eval":
            (sandbox / OPENCODE_EVAL_INPUT).write_bytes(prompt)
        # OpenCode has a stdin prompt, Pi uses an @file as literal prompt input.
        if harness == "pi":
            prompt_file = sandbox / "prompt.txt"
            prompt_file.write_bytes(prompt)
            options.append(f"@{prompt_file}")
            prompt = b""
        completed = subprocess.run(
            build_command(harness, entry, options),
            cwd=root if mode == "--prompt" else sandbox,
            env=env,
            input=prompt,
            stdout=subprocess.PIPE,
            check=False,
        )
    events = parse_events(completed.stdout)
    emit_session(events, harness)
    if mode == "--prompt":
        try:
            append_guard_denials(root, log_directory, events)
        except (OSError, ValueError) as error:
            emit_stderr(f"権限ログを書き込めませんでした: {error}")
    if harness == "opencode":
        answer = opencode_answer(events)
    elif harness == "pi":
        answer = pi_answer(events)
    else:
        answer = terminal_answer(events, harness)
    if completed.returncode:
        return completed.returncode
    if not answer.strip():
        emit_stderr(f"{harness}: モデルの最終応答を取得できませんでした。")
        return 1
    sys.stdout.buffer.write((answer.rstrip("\n") + "\n").encode("utf-8"))
    return 0
