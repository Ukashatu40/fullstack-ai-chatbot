#!/bin/sh
# Starts an isolated API + mock-provider worker for the e2e suite.
# Uses Redis db 12 (wiped first) and never reads .env files, so no real
# provider key is involved.
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REDIS_URL="${E2E_REDIS_URL:-redis://localhost:6379/12}"
export REDIS_URL SKIP_DOTENV=1 APP_ENV=development LLM_PROVIDER=mock
"$ROOT/server/env/bin/python" -c "import redis, os; redis.Redis.from_url(os.environ['REDIS_URL']).flushdb()"
"$ROOT/worker/env/bin/python" "$ROOT/worker/main.py" &
WORKER=$!
trap 'kill $WORKER 2>/dev/null' EXIT INT TERM
cd "$ROOT/server"
env/bin/uvicorn main:api --host 127.0.0.1 --port "${E2E_API_PORT:-3610}"
