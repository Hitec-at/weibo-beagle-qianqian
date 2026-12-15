#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYBIN="$ROOT/.venv/bin/python"
DB_ENV_FILE="$ROOT/cloudrun.private"

if [ ! -x "$PYBIN" ]; then
  echo "缺少项目 Python 环境：$PYBIN" >&2
  exit 1
fi

cd "$ROOT"
exec "$PYBIN" "$ROOT/daily_ops.py" run \
  --fetch \
  --fetch-comments \
  --apply-mysql \
  --db-env-file "$DB_ENV_FILE" \
  "$@"
