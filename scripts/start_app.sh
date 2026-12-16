#!/usr/bin/env bash
# Starts the AI Fake Data Detection App (API server + web app at http://localhost:8000). Ctrl+C stops it.
# Usage: ./scripts/start_app.sh [--port 8080] [--host 0.0.0.0] [--no-browser]
source "$(dirname "$0")/common.sh"
assert_venv
step "Starting the app (press Ctrl+C to stop it)"
exec "$VENV_PY" -m server "$@"
