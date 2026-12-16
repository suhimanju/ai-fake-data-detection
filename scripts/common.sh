#!/usr/bin/env bash
# Shared helpers for the Mac/Linux scripts. Do not run this file directly.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
VENV_PY="$PROJECT_ROOT/.venv/bin/python"

step() { printf '\n\033[36m%s\n%s\n%s\033[0m\n' "======================================================================" "$1" "======================================================================"; }
ok()   { printf '\033[32m[ok] %s\033[0m\n' "$1"; }
warn() { printf '\033[33m[warning] %s\033[0m\n' "$1"; }
fail() { printf '\033[31m[error] %s\033[0m\n' "$1"; }

assert_venv() {
  if [ ! -x "$VENV_PY" ]; then
    fail "The Python environment (.venv) is missing. Run scripts/setup_app.sh first."
    exit 1
  fi
}

run_py() {
  assert_venv
  local code=0
  "$VENV_PY" "$@" || code=$?
  if [ "$code" = 3 ]; then
    warn "Stopped: python $* needs data that is not there yet. Follow the [next step] note above."; exit 3
  elif [ "$code" != 0 ]; then
    fail "python $* failed. Read the messages above."; exit 1
  fi
}
