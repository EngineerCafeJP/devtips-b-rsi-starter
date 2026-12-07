#!/usr/bin/env bash
set -euo pipefail
script_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if ! command -v python3 >/dev/null; then
    echo '評価には Python 3.9 以上が必要です。' >&2
  exit 2
fi
exec python3 -I -B -X utf8 "$script_dir/evaluate.py" "$@"
