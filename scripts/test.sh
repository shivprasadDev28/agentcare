#!/usr/bin/env bash
cd "$(dirname "$0")/../backend"
[ -d ../.venv ] && . ../.venv/bin/activate
python -m pytest -q "$@"
