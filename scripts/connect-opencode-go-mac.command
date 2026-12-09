#!/bin/sh
set -eu
umask 077
root=$(CDPATH= cd -P "$(/usr/bin/dirname "$0")/.." && /bin/pwd -P)
cd "$root"
exec /usr/bin/env -i PATH=/usr/bin:/bin HOME="$root/.local-env/home" TERM=xterm-256color   /usr/bin/python3 -I -B "$root/scripts/_workshop_go_setup.py"
