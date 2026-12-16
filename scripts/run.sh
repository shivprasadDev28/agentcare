#!/usr/bin/env bash
cd "$(dirname "$0")/.."
[ -d .venv ] && . .venv/bin/activate
HOST=$(grep -E '^HA_HOST=' .env 2>/dev/null | cut -d= -f2); HOST=${HOST:-127.0.0.1}
PORT=$(grep -E '^HA_PORT=' .env 2>/dev/null | cut -d= -f2); PORT=${PORT:-8000}
echo "AgentCare on http://localhost:$PORT"
exec python -m uvicorn app.main:app --app-dir backend --host "$HOST" --port "$PORT"
