#!/usr/bin/env bash
#
# Create the project-local Python 3.11 virtual environment and install FinAgentOS.
#
# Uses Python 3.11. Discovery order:
#   1. $FINAGENTOS_PYTHON311 (explicit interpreter path)
#   2. the Windows `py -3.11` launcher
#   3. `python3.11` on PATH
# The `python`/`python3` commands on PATH may resolve to a newer version and are
# not used implicitly. Neither the Hermes installation nor the system Python is
# modified.
#
# Idempotent: re-running updates the existing environment in place.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${PROJECT_ROOT}/.venv"

if [[ -n "${FINAGENTOS_PYTHON311:-}" ]]; then
  INTERPRETER="${FINAGENTOS_PYTHON311}"
elif command -v py >/dev/null 2>&1; then
  INTERPRETER="$(py -3.11 -c 'import sys; print(sys.executable)' 2>/dev/null | tr -d '\r')"
else
  INTERPRETER="$(command -v python3.11 || true)"
fi

if [[ -z "${INTERPRETER}" || ! -f "${INTERPRETER}" ]]; then
  echo "Python 3.11 interpreter not found." >&2
  echo "Set FINAGENTOS_PYTHON311 to the interpreter path, for example:" >&2
  echo "  FINAGENTOS_PYTHON311=/c/Python311/python.exe ./scripts/bootstrap.sh" >&2
  exit 1
fi

version="$("${INTERPRETER}" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
case "${version}" in
  3.11.*) ;;
  *)
    echo "Expected Python 3.11.x, found ${version} at ${INTERPRETER}." >&2
    exit 1
    ;;
esac
echo "Using interpreter ${INTERPRETER} (Python ${version})"

if [[ ! -f "${VENV_DIR}/Scripts/python.exe" ]]; then
  echo "Creating virtual environment at ${VENV_DIR}"
  "${INTERPRETER}" -m venv "${VENV_DIR}"
else
  echo "Virtual environment already exists at ${VENV_DIR}; reusing it."
fi

VENV_PYTHON="${VENV_DIR}/Scripts/python.exe"

venv_version="$("${VENV_PYTHON}" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
case "${venv_version}" in
  3.11.*) ;;
  *)
    echo "The virtual environment must run Python 3.11.x, found ${venv_version}." >&2
    exit 1
    ;;
esac

echo "Upgrading pip"
"${VENV_PYTHON}" -m pip install --upgrade pip

echo "Installing FinAgentOS in editable mode with dev extras"
# The relative path "." is used deliberately: an absolute MSYS-style path
# (e.g. /c/FinAgentOS[dev]) is not accepted by pip as an editable requirement.
cd "${PROJECT_ROOT}"
"${VENV_PYTHON}" -m pip install -e ".[dev]"

echo "Verifying the import"
"${VENV_PYTHON}" -c 'import finagentos; print("finagentos", finagentos.__version__)'

echo "Done. Run the checks with:"
echo "  ./.venv/Scripts/python.exe -m pytest"
echo "  ./.venv/Scripts/python.exe -m ruff check ."
echo "  ./.venv/Scripts/python.exe -m mypy"
