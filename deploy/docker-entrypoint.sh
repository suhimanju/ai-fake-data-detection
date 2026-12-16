#!/usr/bin/env sh
# Container start: create the first admin from AIVD_ADMIN_USER / AIVD_ADMIN_PASSWORD (only if no
# account exists yet), optionally download the default model, then start the server.
set -e
cd /app
if ! python -m server.manage has-users; then
  if [ -n "${AIVD_ADMIN_PASSWORD:-}" ]; then
    python -m server.manage create-admin --username "${AIVD_ADMIN_USER:-admin}"
  else
    echo "[warning] No account yet and AIVD_ADMIN_PASSWORD is not set. Create one with:"
    echo "          docker compose exec app python -m server.manage create-admin"
  fi
fi
if [ "${AIVD_DOWNLOAD_MODELS:-0}" = "1" ]; then
  python tools/check_setup.py --download-models || echo "[warning] model download failed - use the Models page later"
fi
exec python -m server --host "${AIVD_HOST:-0.0.0.0}" --port "${AIVD_PORT:-8000}" --no-browser
