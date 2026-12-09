"""Read an explicitly supplied lecture Go credential, without printing it."""
import os
from pathlib import Path
import re
import stat

GO_MODEL = "opencode-go/glm-5.3-flash"


def go_key(root: Path) -> str:
    explicit = os.environ.get("DEVTIPS_OPENCODE_GO_API_KEY", "").strip()
    path = root / ".local-env" / "open-code-go.key"
    if explicit:
        value = explicit
    elif not path.exists() and not path.is_symlink():
        return ""
    else:
        info = path.lstat()
        if (
            path.resolve() != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or os.name == "posix" and (info.st_mode & 0o077 or info.st_uid != os.getuid())
        ):
            raise ValueError("講座用OpenCode Goキーの保存先を確認してください。")
        try:
            value = path.read_text(encoding="ascii").strip()
        except UnicodeDecodeError:
            raise ValueError("講座用OpenCode Goキーの形式を確認してください。") from None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{15,512}", value):
        raise ValueError("講座用OpenCode Goキーの形式を確認してください。")
    return value


def has_session_login(root: Path) -> bool:
    """Read only the presence of the instructor login, never its value."""
    import sqlite3
    db = root / ".local-env" / "data" / "opencode" / "opencode.db"
    if db.is_symlink() or not db.is_file() or db.resolve() != db:
        return False
    try:
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=3) as conn:
            return conn.execute(
                "select 1 from credential where integration_id = ? and active = 1 limit 1",
                ("opencode",),
            ).fetchone() is not None
    except sqlite3.Error:
        return False


def copy_session_login(root: Path, env: dict, sandbox: Path) -> None:
    """Use the CLI to copy only OpenCode login data into a fresh evaluation DB."""
    import json
    import subprocess
    if not has_session_login(root):
        raise ValueError("講座用 OpenCode のログインが見つかりません。")
    binary = root / ".local-env" / "bin" / ("opencode.exe" if os.name == "nt" else "opencode")
    clean = dict(env)
    for key in ("OPENCODE_DB", "OPENCODE_CONFIG_CONTENT", "OPENCODE_API_KEY"):
        clean.pop(key, None)
    try:
        blob = subprocess.run(
            [str(binary), "--standalone", "auth", "export", "opencode"],
            cwd=root, env=clean, capture_output=True, check=True, timeout=20,
        ).stdout
        rows = json.loads(blob)
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError("invalid scoped auth result")
        del rows
        subprocess.run(
            [str(binary), "--standalone", "auth", "import"],
            cwd=root, env={**clean, "OPENCODE_DB": str(sandbox / "opencode.db")},
            input=blob, capture_output=True, check=True, timeout=20,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("講座用 OpenCode ログインを新規評価セッションに接続できませんでした。") from None
