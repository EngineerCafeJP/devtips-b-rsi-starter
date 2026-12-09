"""Run only the repository's installed workshop harnesses."""

from __future__ import annotations

import getpass
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = {"opencode", "pi", "dsh", "hermes"}
PROVIDER_KEYS = (
    "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY",
    "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY",
    "OPENROUTER_API_KEY", "XAI_API_KEY",
)
OPENCODE_EVAL_INPUT = "evaluation-input.txt"


def local_directory(parent: Path, relative: str) -> Path:
    """Create a directory without following redirects outside its expected path."""
    current = parent
    for part in relative.split("/"):
        current /= part
        current.mkdir(mode=0o700, exist_ok=True)
        if current.resolve(strict=True) != current or not current.is_dir():
            raise ValueError(f"隔離ディレクトリにリンクを利用できません: {current}")
    return current


def resolve_entry(root: Path, harness: str) -> list[str]:
    if harness not in HARNESSES:
        raise ValueError(f"未対応のハーネスです: {harness}")
    local = local_directory(root, ".local-env")
    receipt = local / "bin" / f"{harness}.json"
    if not receipt.is_file():
        raise ValueError(f"{harness} が未導入です。setup を実行してください。")
    if receipt.resolve(strict=True) != receipt:
        raise ValueError(f"インストール情報にリンクを利用できません: {receipt}")

    argv = json.loads(receipt.read_text(encoding="utf-8")).get("argv")
    if not isinstance(argv, list) or not argv:
        raise ValueError(f"インストール情報の argv が無効です: {receipt}")
    paths = []
    for raw in argv:
        if not isinstance(raw, str) or not raw or raw.startswith("-"):
            raise ValueError(f"インストール情報のパスが無効です: {receipt}")
        relative = Path(raw)
        if relative.anchor or ".." in relative.parts:
            raise ValueError(f"インストール情報で相対パスが必要です: {receipt}")
        entry = local / relative
        if not entry.resolve(strict=True).is_relative_to(local) or not entry.is_file():
            raise ValueError(f"インストール先の外を参照しています: {receipt}")
        paths.append(str(entry))
    if Path(paths[0]).suffix.lower() in {".bat", ".cmd", ".ps1"}:
        raise ValueError("ハーネスの起動にシェル用ラッパーを利用できません。")
    return paths


def isolated_environment(root: Path, harness: str) -> dict[str, str]:
    if harness not in HARNESSES:
        raise ValueError(f"未対応のハーネスです: {harness}")
    local = local_directory(root, ".local-env")
    home = local_directory(local, "home")
    config = local_directory(local, "config")
    data = local_directory(local, "data")
    cache = local_directory(local, "cache")
    state = local_directory(local, "state")
    temp = local_directory(local, "temp")

    # Forward terminal and operating system settings. Existing harness settings,
    # API keys, remote endpoints, agent sockets, proxies and injection flags are omitted.
    basic = {
        "TERM", "COLORTERM", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATHEXT", "COMSPEC",
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in basic}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(config),
        LOCALAPPDATA=str(data),
        PROGRAMDATA=str(local_directory(data, "programdata")),
        XDG_CONFIG_HOME=str(config),
        XDG_DATA_HOME=str(data),
        XDG_CACHE_HOME=str(cache),
        XDG_STATE_HOME=str(state),
        TMPDIR=str(temp),
        TMP=str(temp),
        TEMP=str(temp),
        PATH=os.pathsep.join((str(local_directory(local, "bin")), os.environ.get("PATH") or os.defpath)),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        NPM_CONFIG_CACHE=str(local_directory(cache, "npm")),
        NPM_CONFIG_USERCONFIG=os.devnull,
        NPM_CONFIG_GLOBALCONFIG=os.devnull,
        UV_CACHE_DIR=str(local_directory(cache, "uv")),
        UV_NO_CONFIG="1",
        PIP_CONFIG_FILE=os.devnull,
        BUN_INSTALL_CACHE_DIR=str(local_directory(cache, "bun")),
    )
    for key in PROVIDER_KEYS:
        explicit = os.environ.get(f"DEVTIPS_{key}")
        if explicit:
            env[key] = explicit

    if harness == "opencode":
        env.update(
            OPENCODE_CONFIG_DIR=str(local_directory(config, "opencode")),
            OPENCODE_DISABLE_PROJECT_CONFIG="1",
            OPENCODE_DISABLE_CLAUDE_CODE="1",
            OPENCODE_DISABLE_FILEWATCHER="1",
            OPENCODE_DISABLE_AUTOUPDATE="1",
        )
    elif harness == "pi":
        env.update(PI_CODING_AGENT_DIR=str(local_directory(config, "pi")))
    elif harness == "dsh":
        env.update(DSH_HOME=str(local_directory(data, "dsh")))
    elif harness == "hermes":
        env.update(
            HERMES_HOME=str(local_directory(data, "hermes")),
            HERMES_DISABLE_LAZY_INSTALLS="1",
        )

    return env


def build_command(harness: str, entry: list[str], args: list[str]) -> list[str]:
    return [*entry, "--standalone", *args] if harness == "opencode" else [*entry, *args]


def use_opencode_guard(root: Path, env: dict[str, str], *, evaluate: bool) -> None:
    guard = root / ".opencode" / "opencode.json"
    if guard.resolve(strict=True) != guard:
        raise ValueError("OpenCode の権限設定にリンクを利用できません。")
    definition = json.loads(guard.read_text(encoding="utf-8"))
    if not isinstance(definition.get("permissions"), list) or not definition["permissions"]:
        raise ValueError("OpenCode の権限設定が空です。")
    if evaluate:
        # OpenCode's free provider expects native tools. Offer only the input
        # already supplied to the model and the current session's task list.
        approved = (("read", OPENCODE_EVAL_INPUT), ("todowrite", "*"))
        definition["permissions"] = [
            {"action": "*", "resource": "*", "effect": "deny"},
            *({"action": tool, "resource": resource, "effect": "allow"} for tool, resource in approved),
        ]
        definition["policies"].extend([
            {"action": "tool.use", "resource": "*", "effect": "deny"},
            *({"action": "tool.use", "resource": f"{tool}:{resource}", "effect": "allow"} for tool, resource in approved),
        ])
        # The eval caller supplies exactly the task-specific context.
        definition.pop("instructions", None)
        definition.pop("skills", None)
    else:
        check_guarded_paths(root)
        # Config content interprets both of these relative to the invocation location.
        definition["instructions"] = [str(root / "workspace" / "AGENTS.md")]
        definition["skills"] = [str(root / "workspace" / "skills")]
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(definition, ensure_ascii=True)


def check_guarded_paths(root: Path) -> None:
    # OpenCode v2.4.5's permission resources are lexical paths. Do not let a
    # file in an allowed course path resolve to a different filesystem object.
    entries = [path for path in root.iterdir() if path.name.casefold() not in {".local-env", ".git"}]
    while entries:
        path = entries.pop()
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        reparse_point = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        if reparse_point or (not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
            raise ValueError(f"権限付き起動はリンクまたは特殊ファイルを含むと使用できません: {path.relative_to(root)}")
        if stat.S_ISDIR(info.st_mode):
            entries.extend(path.iterdir())


def check_opencode_system_config() -> None:
    # v2.4.5's CLI can disable project discovery, but it still reads managed
    # system config and MDM policy. Refuse to start if that extra source exists.
    paths: list[Path] = []
    if sys.platform == "darwin":
        import pwd

        managed = Path("/Library/Managed Preferences")
        username = pwd.getpwuid(os.getuid()).pw_name
        paths = [
            Path("/Library/Application Support/opencode"),
            managed / "ai.opencode.managed.plist",
            managed / username / "ai.opencode.managed.plist",
        ]
    elif os.name == "nt":
        # PROGRAMDATA is already redirected for the child process.
        return
    else:
        paths = [Path("/etc/opencode")]
    if any(path.exists() for path in paths):
        raise ValueError("管理者設定のある OpenCode はこのラッパーから起動できません。")


def validated_input(root: Path, model: str, prompt_path: str) -> tuple[str, str, bytes]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.:/@+#-]*", model):
        raise ValueError("モデルは provider/model 形式で明示してください。")
    provider, model_id = model.split("/", 1)
    logs = root / "logs"
    prompt = Path(prompt_path)
    if (
        not prompt.is_absolute()
        or logs.resolve(strict=True) != logs
        or prompt.resolve(strict=True) != prompt
        or not prompt.is_relative_to(logs)
    ):
        raise ValueError("入力ファイルにはリポジトリ直下 logs/ 内の絶対パスを指定してください。")
    if not prompt.is_file():
        raise ValueError("入力ファイルに通常のファイルを指定してください。")
    contents = prompt.read_bytes()
    if not contents.decode("utf-8").strip():
        raise ValueError("入力ファイルが空です。")
    return provider, model_id, contents


def prompt_openrouter_key() -> str:
    """Read a session-only OpenRouter credential in a trusted local terminal."""
    if not sys.stdin.isatty():
        raise ValueError("通常のターミナルから起動してください。OpenCodeチャットやパイプは使えません。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("OpenRouter APIキー（入力は表示されません）: ").strip()
        except getpass.GetPassWarning:
            raise ValueError("キーを非表示にできないため中止しました。通常のターミナルを使ってください。") from None
    if not re.fullmatch(r"sk-or-[A-Za-z0-9_.-]{12,512}", key):
        raise ValueError("OpenRouter APIキーの形式を確認してください。キーは保存していません。")
    return key


def isolate_openrouter_auth(env: dict[str, str], scratch: Path) -> None:
    """Keep both SQLite and its legacy auth.json import out of the shared data path."""
    data = scratch / "data"
    data.mkdir(mode=0o700)
    env.update(XDG_DATA_HOME=str(data), LOCALAPPDATA=str(data),
               OPENCODE_DB=str(scratch / "opencode.db"))


def main(arguments: list[str]) -> int:
    if sys.version_info < (3, 9):
        print("Python 3.9 以上が必要です。", file=sys.stderr)
        return 1
    if not arguments or arguments[0] in {"-h", "--help"}:
        print("run-harness <opencode|pi|dsh|hermes> [--version|--help]")
        print("run-harness <opencode|pi|dsh|hermes> --eval <provider/model> <logs 内の絶対パス>")
        print("run-harness opencode --openrouter   # OpenRouterを使う対話画面")
        print("run-harness opencode --prompt <provider/model> <logs 内の絶対パス>")
        return 0

    harness, *options = arguments
    entry = resolve_entry(ROOT, harness)
    env = isolated_environment(ROOT, harness)
    if options in (["--version"], ["--help"]):
        return subprocess.call(build_command(harness, entry, options), cwd=ROOT, env=env)

    if harness == "opencode":
        check_opencode_system_config()

    # The entry script is started with Python's isolated mode. Import only
    # the repository's own adapter from beside this script.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _harness_session import interactive, run_prompt

    if not options:
        return interactive(ROOT, harness, entry, env)
    if harness == "opencode" and options == ["--openrouter"]:
        try:
            env["OPENROUTER_API_KEY"] = prompt_openrouter_key()
        except EOFError:
            raise ValueError("キーの入力が中断されました。") from None
        except KeyboardInterrupt:
            return 130
        # A saved account otherwise overrides the key in the environment.
        # Use a fresh project-local database; do not remove the existing account.
        with tempfile.TemporaryDirectory(prefix="openrouter-ui-", dir=env["TMPDIR"]) as scratch:
            isolate_openrouter_auth(env, Path(scratch))
            return interactive(ROOT, harness, entry, env)
    if len(options) == 3 and options[0] in {"--eval", "--prompt"}:
        mode, model, prompt_path = options
        if mode == "--prompt" and harness != "opencode":
            raise ValueError("--prompt は OpenCode の権限付き実行専用です。他は --eval を指定してください。")
        provider, model_id, prompt = validated_input(ROOT, model, prompt_path)
        return run_prompt(ROOT, harness, entry, env, mode, provider, model_id, prompt, Path(prompt_path).parent)
    raise ValueError("引数が無効です。run-harness --help を確認してください。")


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, ValueError) as error:
        sys.stderr.buffer.write(f"run-harness: {error}\n".encode("utf-8", "replace"))
        raise SystemExit(1)
