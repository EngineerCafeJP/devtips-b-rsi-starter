#!/bin/sh
set -eu
umask 077
root=$(CDPATH= cd -P "$(/usr/bin/dirname "$0")/.." && /bin/pwd -P)
parent=$(/usr/bin/dirname "$root")
while :; do
  for name in .git .hg; do
    if [ -e "$parent/$name" ] || [ -L "$parent/$name" ]; then
      printf '%s\n' '上位に別の作業リポジトリがあるため中止しました。'; exit 2
    fi
  done
  [ "$parent" = / ] && break
  parent=$(/usr/bin/dirname "$parent")
done
cd "$root"
for item in .local-env .local-env/home .local-env/temp logs workspace workspace/AGENTS.md; do
  if [ -L "$root/$item" ]; then printf '%s\n' '隔離先にリンクがあるため中止しました。'; exit 2; fi
done
/bin/mkdir -p "$root/.local-env/home" "$root/.local-env/temp" "$root/logs"
printf '%s\n' 'Dev&Tips B 第2回｜OpenCode内で実演します'   '入力欄に !./eval/run_eval.sh と入力してReturn（ライブ実行）'   '回線不調時だけ !./eval/run_eval.sh --replay（収録結果の再生）'
exec /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin   HOME="$root/.local-env/home" TMPDIR="$root/.local-env/temp/"   LANG=ja_JP.UTF-8 LC_CTYPE=ja_JP.UTF-8   TERM=xterm-256color COLORTERM=truecolor   "$root/scripts/run-harness.sh" opencode
