#!/bin/sh
# Run from any working directory. Only source a .env that you control.
set -eu
umask 077
cd "$(dirname "$0")"
if [ -f ./.env ]; then
  set -a
  . ./.env
  set +a
fi
exec "${PYTHON_BIN:-python3}" -m radar.bot "$@"
