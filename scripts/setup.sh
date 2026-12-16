#!/usr/bin/env bash
# One-time setup: virtualenv + Python packages + checks.
set -e
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
$PY -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
echo
echo "Checking Ollama..."
if command -v ollama >/dev/null 2>&1; then
  ollama list || true
  ollama list 2>/dev/null | grep -q "qwen2.5:3b-instruct" || echo "!! model missing: run  ollama pull qwen2.5:3b-instruct"
else
  echo "!! Ollama not found. The app still works in offline mode (no LLM)."
fi
echo "Setup done. Start the app with: scripts/run.sh"
