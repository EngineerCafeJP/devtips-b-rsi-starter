#!/bin/bash
set -euo pipefail

scripts_dir="$(CDPATH='' cd -- "$(/usr/bin/dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec /usr/bin/python3 -E -S -B -X utf8 "$scripts_dir/_setup.py" "$@"
