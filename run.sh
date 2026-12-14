#!/bin/sh
# Run from any working directory. Only source a .env that you control.
set -eu
umask 077
cd "$(dirname "$0")"
# A watcher prompts once; a local .env may configure the bot but not replace that token.
watch_launch="${RADAR_WATCH_LAUNCH:-0}"
if [ "$watch_launch" = "1" ]; then
  watch_token="${TELEGRAM_BOT_TOKEN:?Watcher token is required}"
  watch_python="${PYTHON_BIN:?Watcher Python is required}"
  readonly watch_launch watch_token watch_python
fi
if [ -f ./.env ]; then
  set -a
  . ./.env
  set +a
fi
if [ "$watch_launch" = "1" ]; then
  export TELEGRAM_BOT_TOKEN="$watch_token"
  PYTHON_BIN="$watch_python"
  unset RADAR_WATCH_LAUNCH
fi
exec "${PYTHON_BIN:-python3}" -m radar.bot "$@"
