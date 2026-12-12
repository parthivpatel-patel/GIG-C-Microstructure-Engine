#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

export PYTHONPATH="${ROOT}/build/release/python${PYTHONPATH:+:${PYTHONPATH}}"
echo "Starting GIG Workstation from ${ROOT} (auto-loading local .env if present)..."
exec "$PYTHON" -m terminal.server
