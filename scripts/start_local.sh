#!/usr/bin/env sh
# FinAgentOS local workspace launcher (POSIX: macOS/Linux/WSL).
# Starts the loopback-only API and serves the prebuilt browser workspace.

set -eu
PORT="${PORT:-8000}"
ROOT="${ROOT:-finagentos-workspaces}"
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

if [ -x "$PROJECT_ROOT/.venv/bin/python" ]; then
  PYTHON="$PROJECT_ROOT/.venv/bin/python"
elif [ -x "$PROJECT_ROOT/.venv/Scripts/python.exe" ]; then
  PYTHON="$PROJECT_ROOT/.venv/Scripts/python.exe"
else
  echo "Python 3.11 project venv not found under $PROJECT_ROOT/.venv" >&2
  echo "Create it with: python3.11 -m venv .venv && .venv/bin/pip install -e '.[api]'" >&2
  exit 1
fi

if ! "$PYTHON" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  echo "The API extras are not installed." >&2
  echo "Install them with: $PYTHON -m pip install -e '.[api]'" >&2
  exit 1
fi

if command -v curl >/dev/null 2>&1 && curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
  echo "Port ${PORT} is already serving a local service. Choose another port: PORT=8001 $0" >&2
  exit 1
fi

cd "$PROJECT_ROOT"
echo "Starting FinAgentOS on http://127.0.0.1:${PORT}/"
exec "$PYTHON" -m finagentos ui --root "$ROOT" --port "$PORT"
