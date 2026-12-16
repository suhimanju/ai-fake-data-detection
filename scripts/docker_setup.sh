#!/usr/bin/env bash
# Sets up and starts the app with Docker (Mac / Linux): checks Docker, writes .env (asks for the admin
# password), builds the image, starts the containers and opens the app.
# Usage: ./scripts/docker_setup.sh [--full] [--download-models] [--port 8000]
set -euo pipefail
cd "$(dirname "$0")/.."
FULL=0; DL=1; PORT=8000
while [ $# -gt 0 ]; do case "$1" in --full) FULL=1 ;; --download-models) DL=1 ;; --skip-models) DL=0 ;; --port) PORT="$2"; shift ;; esac; shift; done
step() { printf '\n\033[36m%s\033[0m\n' "$1"; }

step "STEP 1/4  Docker"
command -v docker >/dev/null || { echo "[error] Docker is not installed: https://docs.docker.com/get-docker/"; exit 1; }
docker info >/dev/null 2>&1 || { echo "[error] Docker is not running. Start Docker (Desktop) and try again."; exit 1; }
echo "[ok] Docker is running"

step "STEP 2/4  Settings (.env)"
if [ -f .env ]; then echo "[ok] .env already exists - keeping it"
else
  read -r -s -p "Choose the admin password (8+ characters, letters and numbers): " PW; echo
  sed -e "s|^AIVD_ADMIN_PASSWORD=.*|AIVD_ADMIN_PASSWORD=${PW}|" -e "s|^AIVD_PORT_HOST=.*|AIVD_PORT_HOST=${PORT}|" .env.example > .env
  [ "$DL" = 1 ] && sed -i.bak "s|^AIVD_DOWNLOAD_MODELS=.*|AIVD_DOWNLOAD_MODELS=1|" .env
  [ "$FULL" = 1 ] && sed -i.bak -E "s/^# (AIVD_DB_BACKEND|AIVD_MONGODB_URL|AIVD_STORAGE_BACKEND|AIVD_S3_BUCKET|AIVD_S3_ENDPOINT_URL|AIVD_S3_REGION|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)=/\1=/" .env
  rm -f .env.bak; chmod 600 .env; echo "[ok] .env written"
fi
mkdir -p imports

step "STEP 3/4  Building the image and starting the containers (the first build takes 5-15 minutes)"
if [ "$FULL" = 1 ]; then docker compose --profile full up -d --build; else docker compose up -d --build; fi

step "STEP 4/4  Waiting for the app"
for i in $(seq 1 90); do curl -fsS "http://localhost:${PORT}/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
echo "[ok] The app is running at http://localhost:${PORT}  (API docs: http://localhost:${PORT}/docs)"
echo "     Stop: docker compose stop    Start again: docker compose start    Logs: docker compose logs -f app"
(command -v xdg-open >/dev/null && xdg-open "http://localhost:${PORT}") || (command -v open >/dev/null && open "http://localhost:${PORT}") || true
