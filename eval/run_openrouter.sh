#!/usr/bin/env bash
set -euo pipefail
d="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec "$d/run_eval.sh" --openrouter "$@"
