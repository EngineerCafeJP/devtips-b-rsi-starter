"""Probe real OpenCode through a native Windows console. Never print raw frames/keys."""

from __future__ import annotations

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
import sys
from threading import Thread
import time

from winpty import PtyProcess


ROOT = Path.cwd()
STATE = ROOT / ".local-env"
LEGACY_TEST_KEY = "sk-or-v1-synthetic-old-win-console-do-not-use"
TEST_KEY = "sk-or-v1-synthetic-win-console-do-not-use"
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][A-Za-z0-9])")


class Console:
    def __init__(self, executable: str, options: list[str], entry: str):
        os.environ["PYWINPTY_BACKEND"] = "0"
        self.pty = PtyProcess.spawn(
            [executable, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "RemoteSigned",
             "-File", str(ROOT / entry), *options],
            cwd=str(ROOT),
            env={**os.environ, "TERM": "xterm-256color", "PYWINPTY_BACKEND": "0"},
            dimensions=(42, 140),
        )
        self.events = Queue()
        Thread(target=self.feed, daemon=True).start()
        self.output = ""

    def feed(self) -> None:
        while True:
            try:
                data = self.pty.read(65536)
            except (EOFError, OSError):
                self.events.put(None)
                return
            if data:
                self.events.put(data)

    def clean(self) -> str:
        return ANSI.sub("", self.output)

    def wait(self, condition, *, seconds: int = 25, label: str, poll: bool = False) -> str:
        until = time.monotonic() + seconds
        while True:
            clean = self.clean()
            if condition(clean.lower()):
                return clean
            remaining = until - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"{label}: timed out; output length={len(clean)}")
            try:
                item = self.events.get(timeout=min(0.5, remaining) if poll else remaining)
            except Empty:
                if poll:
                    continue
                raise AssertionError(f"{label}: timed out; output length={len(clean)}") from None
            if item is None:
                raise AssertionError(f"{label}: OpenCode console closed; output length={len(clean)}")
            self.output = (self.output + item)[-1_000_000:]

    def send(self, value: str) -> None:
        self.pty.write(value)

    def close(self) -> None:
        if self.pty.isalive():
            # End the disposable process tree if the TUI does not exit on Ctrl+C.
            try:
                self.send("\x03")
            except EOFError:
                pass
            time.sleep(0.3)
        if self.pty.isalive():
            subprocess.run(["taskkill.exe", "/PID", str(self.pty.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        self.pty.close(force=True)


@contextmanager
def console(executable, options, entry="scripts/run-harness.ps1"):
    instance = Console(executable, options, entry)
    try:
        yield instance
    finally:
        instance.close()


def appears(x, *needles):
    return any(s in x for s in needles)


def model_search(term: Console, query: str, provider: str) -> None:
    term.wait(lambda x: appears(x, "ask anything", "ctrl+p", "ctrl+t", "ctrl+x", "/models"),
              label="TUI home")
    time.sleep(0.7)
    term.send("/models")
    time.sleep(0.3)
    term.send("\r")
    term.wait(lambda x: appears(x, "search models", "select model", "favorite ctrl+f",
                               "connect integration ctrl+a"), label="model picker")
    term.output = ""
    term.send(query)
    term.wait(lambda x: provider in x and "deepseek v4.1 flash" in x, label=f"{provider} search result")


def validate_db_has_no_stored_credential() -> None:
    databases = list((STATE / "temp").glob("openrouter-ui-*/opencode.db"))
    if len(databases) != 1:
        raise AssertionError(f"Expected one isolated DB, found {len(databases)}")
    with closing(sqlite3.connect(databases[0].as_uri() + "?mode=ro", uri=True)) as db:
        tables = [name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
        credential_counts = [
            db.execute('SELECT COUNT(*) FROM "' + name + '"').fetchone()[0]
            for name in tables if re.fullmatch(r"[A-Za-z_]+", name) and "credential" in name
        ]
        if not credential_counts or any(credential_counts):
            raise AssertionError("Legacy stored authentication was not isolated")


def check_evaluation_input(executable: str) -> None:
    # An invalid-format sentinel confirms the boundary without sending a request.
    marker = "synthetic-cannot-be-an-openrouter-key"
    before = {p.name for p in (ROOT / "logs").iterdir()}
    with console(executable, [], entry="eval/run_openrouter.ps1") as term:
        term.wait(lambda x: "deepseek/deepseek-v4.1-flash" in x, label="model ID input")
        term.send("deepseek/deepseek-v4.1-flash\r")
        term.wait(lambda x: "openrouter api" in x, label="separate masked key input")
        term.send(marker + "\r")
        output = term.wait(lambda x: "キーの形式" in x, label="invalid key format rejected")
        if marker in output:
            raise AssertionError("The evaluator displayed a test credential")
    if {p.name for p in (ROOT / "logs").iterdir()} != before:
        raise AssertionError("Bad credential created a new evaluation log")
    print("PASS real Windows evaluator console: separate model input, masked invalid key, no inference")


def check_openrouter_picker(executable: str) -> None:
    # Synthetic markers only. Open the picker but never submit a model prompt here.
    legacy = STATE / "data" / "opencode" / "auth.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    if legacy.exists():
        raise AssertionError("This test must only run in a new disposable checkout")
    payload = json.dumps({"openrouter": {"type": "api", "key": LEGACY_TEST_KEY}})
    legacy.write_text(payload, encoding="utf-8")
    with console(executable, ["opencode", "--openrouter"]) as term:
        term.wait(lambda x: "openrouter api" in x, label="masked input prompt")
        term.send(TEST_KEY + "\r")
        term.wait(lambda x: appears(x, "ask anything", "ctrl+p", "ctrl+t", "ctrl+x", "/models"),
                  label="OpenRouter TUI home")
        if TEST_KEY in term.clean() or LEGACY_TEST_KEY in term.clean():
            raise AssertionError("A test credential was visible in the terminal")
        validate_db_has_no_stored_credential()
        model_search(term, "deepseek v4.1 flash", "openrouter")
        if TEST_KEY in term.clean() or LEGACY_TEST_KEY in term.clean():
            raise AssertionError("A test credential was visible in the model picker")
    if legacy.read_text(encoding="utf-8") != payload:
        raise AssertionError("Old auth fixture was modified")
    legacy.unlink()
    print("PASS real Windows OpenCode console: masked key, stale-auth isolation, OpenRouter model picker; no OpenRouter inference")


FREE_QUOTA = ("http 429", "used today's free messages", "free usage limit", "rate limit")
FREE_TUI_PROMPT = "One word: spell 3+6 in uppercase."


def free_tui_state():
    # The terminal's incremental redraws can join unrelated text (e.g.
    # "thoughtNINE"). Verify the actual prompt and finished answer in this
    # disposable OpenCode database, without logging any rows or paths.
    database = STATE / "data" / "opencode" / "opencode.db"
    if not database.is_file():
        return "database absent"
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            user = db.execute(
                "SELECT session_id, seq FROM session_message WHERE type='user' "
                "AND json_extract(data, '$.text') = ? ORDER BY time_created DESC LIMIT 1",
                (FREE_TUI_PROMPT,),
            ).fetchone()
            if user is None:
                return "prompt not persisted"
            session, seq = user
            answers = db.execute(
                "SELECT m.data, p.data FROM session_message m "
                "JOIN session_part p ON p.message_id=m.id "
                "WHERE m.session_id=? AND m.seq>? AND m.type='assistant' AND p.type='text'",
                (session, seq),
            )
            for message, part in answers:
                metadata, chunk = json.loads(message), json.loads(part)
                model = metadata.get("model", {})
                if (model.get("providerID") == "opencode" and model.get("id") == "deepseek-v4.1-flash-free"
                        and metadata.get("finish") == "stop" and chunk.get("text", "").strip().upper() == "NINE"):
                    return "exact finished answer"
            return "prompt persisted but no matching finished answer"
    except sqlite3.Error:
        return "database not measurable"


def check_free_live(executable: str) -> None:
    with console(executable, ["opencode"]) as term:
        home = term.wait(lambda x: "ask anything" in x, label="Free TUI home").lower()
        if not re.search(r"deepseek v4\.1 flash free\s+opencode", home):
            model_search(term, "deepseek v4.1 flash free", "opencode")
            term.send("\r")
            # A native terminal can redraw only the changed cells after the
            # picker closes; the complete provider label may not be replayed.
            # Confirm the submitted route via the finished session DB instead.
            print("Free TUI: chose the Free picker candidate; verifying route from the session", flush=True)
        else:
            print("Free TUI: OpenCode DeepSeek V4.1 Flash Free is shown", flush=True)
        time.sleep(0.8)
        term.output = ""
        # Type a short synthetic prompt as actual keystrokes; no key or answer
        # is sent in this prompt, and the echo is not proof of a model answer.
        for char in FREE_TUI_PROMPT:
            term.send(char)
            time.sleep(0.025)
        time.sleep(0.6)
        print("Free TUI: sent synthetic keystrokes and Return", flush=True)
        term.send("\r")
        try:
            output = term.wait(
                lambda x: appears(x, *FREE_QUOTA, "temporarily unavailable") or
                ("nine" in x and free_tui_state() == "exact finished answer"),
                seconds=120, poll=True,
                label="Free live inference",
            ).lower()
        except AssertionError:
            current = " ".join(term.clean().lower().split())
            print("Free TUI state (synthetic prompt only): "
                  f"echo={'spell 3+6' in current}; stored={free_tui_state()}; "
                  f"session_ui={appears(current, 'esc interrupt', 'thinking', 'ctrl+x')}; "
                  f"pending={appears(current, 'queued', 'waiting', 'retry')}; "
                  f"network_hint={appears(current, 'api error', 'no route', 'connection', 'timeout')}",
                  flush=True)
            raise
        if free_tui_state() == "exact finished answer":
            print("PASS real Windows OpenCode Free TUI: native screen plus verified finished answer NINE", flush=True)
        elif appears(output, *FREE_QUOTA):
            print("BLOCKED Free TUI inference by provider quota; not a successful inference", flush=True)
        else:
            print("BLOCKED Free TUI inference by provider unavailability; not a successful inference", flush=True)


def check_free_evaluation(executable: str) -> None:
    """Live control through the actual participant PowerShell command."""
    directory = ROOT / "logs"
    before = {p.name for p in directory.iterdir() if p.is_dir()}
    command = [executable, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "RemoteSigned",
               "-File", str(ROOT / "eval/run_eval.ps1")]
    with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            exit_code = child.wait(timeout=420)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if child.poll() is None:
                child.kill()
            raise AssertionError("Free PowerShell live evaluator did not finish within 420 seconds") from None
    summaries = [p / "summary.json" for p in directory.iterdir() if p.is_dir() and p.name not in before
                 and (p / "summary.json").is_file()]
    if len(summaries) != 1:
        raise AssertionError(f"Free PowerShell live evaluator exit={exit_code} but no unique summary was written")
    result = json.loads(summaries[0].read_text(encoding="utf-8"))
    cases = result.get("cases", [])
    expected = "opencode:opencode/deepseek-v4.1-flash-free"
    if result.get("mode") != "live" or len(cases) != 3 or result.get("exit_code") != exit_code:
        raise AssertionError("Free PowerShell live summary mode, cases or exit code did not match")
    if any(case.get(role) != expected for case in cases for role in ("worker", "judge")):
        raise AssertionError("Free PowerShell live summary did not prove the intended model for both roles")
    errors = [case for case in cases if case["verdict"] == "ERROR"]
    passed = sum(case["verdict"] == "PASS" for case in cases)
    if errors and all("provider.free-limit" in case.get("error", "") for case in errors):
        print(f"BLOCKED Free Windows PowerShell live evaluator: provider quota, pass={passed}/3, "
              f"ERROR={len(errors)}, exit={exit_code}; not a successful complete inference", flush=True)
    elif errors:
        kinds = [re.search(r"provider[.][a-z-]+|HTTP [45][0-9]{2}", case.get("error", "")) for case in errors]
        print(f"Free Windows PowerShell evaluator signals: {[m.group(0) if m else 'other' for m in kinds]}", flush=True)
        raise AssertionError(f"Free PowerShell live evaluator returned ERROR={len(errors)}, exit={exit_code}")
    else:
        print(f"PASS real Windows PowerShell Free live evaluation: pass={passed}/3, ERROR=0, exit={exit_code}", flush=True)


if __name__ == "__main__":
    try:
        check_evaluation_input(sys.argv[1])
        check_openrouter_picker(sys.argv[1])
    except AssertionError as error:
        raise SystemExit(str(error)) from None

    failures = []
    tests = [check_free_evaluation]
    if os.environ.get("DEVTIPS_CI_WINDOWS_FREE_TUI") == "1":
        tests.insert(0, check_free_live)
    else:
        print("NOT RUN: optional Windows Free TUI live diagnosis (manual dispatch only)", flush=True)
    for test in tests:
        try:
            test(sys.argv[1])
        except AssertionError as error:
            failures.append(str(error))
            print(f"FAIL {error}", flush=True)
    if failures:
        raise SystemExit("; ".join(failures))
