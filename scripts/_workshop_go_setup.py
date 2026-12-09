"""Interactive instructor-only OpenCode Go setup."""
import getpass
import json
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
local = root / ".local-env"
target = local / "open-code-go.key"
model = "opencode-go/deepseek-v4.1-flash"
if local.is_symlink() or target.is_symlink() or target.exists():
    raise SystemExit("既存の講座用キーがあります。上書きせず終了します。")
(root / "logs").mkdir(exist_ok=True, mode=0o700)
if not sys.stdin.isatty():
    raise SystemExit("Finderから「OpenCode Goを接続.command」をダブルクリックしてください。")
key = getpass.getpass("契約したワークスペースのAPIキーを貼り付けてReturn（文字は表示されません）: ").strip()
if not re.fullmatch(r"[A-Za-z0-9_.-]{15,512}", key):
    raise SystemExit("APIキーの形式を確認してください。キーは保存していません。")
fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, "w", encoding="ascii") as file:
    file.write(key + "\n")
del key

config = root / "config/runners.json"
guard = root / ".opencode/opencode.json"
if any(p.is_symlink() or not p.is_file() for p in (config, guard)):
    target.unlink()
    raise SystemExit("講座用の設定ファイルを確認してください。")
import tempfile

try:
    # Use the same isolated Worker/Judge adapter and fixed Go route used for class.
    # Never forward subprocess output: neither credentials nor raw headers are printed.
    print("講座用のGoモデルに接続できるか確認しています。", flush=True)
    with tempfile.TemporaryDirectory(prefix="go-check-", dir=root / "logs") as d:
        prompt = Path(d) / "prompt.txt"
        prompt.write_text("Reply with exactly GO_CONNECTED. Do not use any tools.\n")
        check = subprocess.run(
            [str(root / "scripts/run-harness.sh"), "opencode", "--eval", model, str(prompt)],
            cwd=root, capture_output=True, timeout=75,
        )
    if check.returncode != 0 or b"GO_CONNECTED" not in check.stdout:
        if b"401" in check.stderr or b"Unauthorized" in check.stderr:
            reason = "認証が拒否されました。キーとワークスペースを確認してください。"
        elif b"403" in check.stderr or b"restricted" in check.stderr:
            reason = "Go利用が許可されていません。契約とDeepSeekの利用設定を確認してください。"
        elif b"429" in check.stderr:
            reason = "Goの利用上限またはレート制限に達しています。"
        else:
            reason = "Goから想定した応答を受け取れませんでした。"
        raise ValueError(reason)
except BaseException as e:
    target.unlink(missing_ok=True)
    if isinstance(e, ValueError):
        print(str(e), file=sys.stderr)
    raise SystemExit("接続未確認。キーは保持せず、元のモデル設定を残しました。")

print("接続成功。Go実行は OpenCode の入力欄で !./eval/run_eval.sh --go を使います。")
print("既定の無料モデルと配布用設定は変更していません。")
