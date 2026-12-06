#!/usr/bin/env bash
#
# Create the project-local Python 3.11 virtual environment and install FinAgentOS.
#
# Uses the explicit 3.11 interpreter documented in docs/ARCHITECTURE.md section 14.
# The `python`/`python3` commands on PATH resolve to 3.14 on this machine and are
# not used. Neither the Hermes installation nor the system Python is modified.
#
# Idempotent: re-running updates the existing environment in place.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INTERPRETER="C:/Users/pebeb/AppData/Local/Programs/Python/Python311/python.exe"
VENV_DIR="${PROJECT_ROOT}/.venv"

if [[ ! -f "${INTERPRETER}" ]]; then
  echo "Python 3.11 interpreter not found at ${INTERPRETER}." >&2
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
