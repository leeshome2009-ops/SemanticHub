#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  --demo)
    export HUB_DEMO=1
    export HUB_DATABASE="${HUB_DATABASE:-runtime/demo.sqlite3}"
    echo '演示模式允许切换身份，只可使用虚构数据。'
    ;;
  --private)
    export HUB_DEMO=0
    : "${HUB_USERS:?请先按照 README.md 设置 HUB_USERS}"
    export HUB_DATABASE="${HUB_DATABASE:-runtime/private.sqlite3}"
    ;;
  *) echo 'Usage: bash run.sh --demo | --private'; exit 2 ;;
esac
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
if [ ! -f .venv/installed.txt ] || ! cmp -s requirements.txt .venv/installed.txt; then
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
  cp requirements.txt .venv/installed.txt
fi
if [ ! -s ui/dist/index.html ] || [ "${HUB_REBUILD:-0}" = "1" ]; then
  (cd ui && npm ci --no-audit --no-fund && npm run build)
fi
exec .venv/bin/python -m uvicorn app.main:app --host "${HUB_HOST:-127.0.0.1}" --port "${PORT:-3000}"
