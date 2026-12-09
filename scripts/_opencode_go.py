"""Read an explicitly supplied lecture Go credential, without printing it."""
import os
from pathlib import Path
import re
import stat

GO_MODEL = "opencode-go/deepseek-v4.1-flash"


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
