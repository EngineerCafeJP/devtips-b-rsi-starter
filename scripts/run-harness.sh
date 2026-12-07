#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
python=python3
if [[ -x /usr/bin/python3 && "$OSTYPE" == darwin* ]]; then
  python=/usr/bin/python3
fi
if ! command -v "$python" >/dev/null 2>&1; then
  printf '%s\n' 'Python 3.9 以上が必要です。' >&2
  exit 1
fi
exec "$python" -X utf8 -I -B "$script_dir/_harness.py" "$@"
