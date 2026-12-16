#!/usr/bin/env bash
# Checks the Docker setup end to end: the image builds, the app and MongoDB start and become healthy, the admin can sign in,
# the database is MongoDB, and data and sign-in survive a restart.  Needs Docker and a .env file (run docker_setup.sh first, or copy .env.example).
# Usage: ./scripts/verify_docker.sh [--scale]      --scale also starts the second app copy and nginx and checks they share the work
# It does NOT delete your data (no "down -v").
set -uo pipefail
cd "$(dirname "$0")/.."
SCALE=0; [ "${1:-}" = "--scale" ] && SCALE=1
PASS=0; FAIL=0
ok()   { printf '  \033[32m[ok]\033[0m   %s\n' "$1"; PASS=$((PASS+1)); }
bad()  { printf '  \033[31m[FAIL]\033[0m %s\n' "$1"; FAIL=$((FAIL+1)); }
chk()  { if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }
command -v docker >/dev/null || { echo "[FAIL] Docker is not installed"; exit 2; }
docker info >/dev/null 2>&1 || { echo "[FAIL] Docker is not running"; exit 2; }
[ -f .env ] || { echo "[FAIL] No .env file. Run ./scripts/docker_setup.sh first (or: cp .env.example .env and edit the password)"; exit 2; }
set -a; . ./.env; set +a
PORT="${AIVD_PORT_HOST:-8000}"; USER_="${AIVD_ADMIN_USER:-admin}"; PW="${AIVD_ADMIN_PASSWORD:-}"
PROFILE=""; [ $SCALE = 1 ] && PROFILE="--profile scale --profile full"
echo "STEP 1/6  Build and start (the first build takes 5-15 minutes)"
docker compose $PROFILE up -d --build || { bad "docker compose up failed (see the messages above; company proxy or registry blocked?)"; exit 1; }
echo "STEP 2/6  Wait for the app to answer"
for i in $(seq 1 90); do curl -fsS "http://localhost:${PORT}/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
chk "health answers on port ${PORT}" "curl -fsS http://localhost:${PORT}/api/v1/health"
chk "MongoDB container is healthy" "[ \"\$(docker compose ps mongodb --format '{{.Health}}')\" = healthy ]"
echo "STEP 3/6  Sign in"
TOKEN=$(curl -fsS -X POST "http://localhost:${PORT}/api/v1/auth/login" -H 'Content-Type: application/json' -d "{\"username\":\"${USER_}\",\"password\":\"${PW}\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])' 2>/dev/null || true)
chk "admin can sign in" "[ -n \"$TOKEN\" ]"
chk "datasets list works" "curl -fsS -H 'Authorization: Bearer $TOKEN' http://localhost:${PORT}/api/v1/datasets"
echo "STEP 4/6  Database"
chk "the app uses MongoDB" "docker compose exec -T app python -c \"from server.db import get_db; import sys; sys.exit(0 if get_db().name=='mongodb' else 1)\""
echo "STEP 5/6  Restart: sign-in and data must survive"
docker compose restart app >/dev/null 2>&1
for i in $(seq 1 60); do curl -fsS "http://localhost:${PORT}/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
chk "admin can sign in again after the restart" "curl -fsS -X POST http://localhost:${PORT}/api/v1/auth/login -H 'Content-Type: application/json' -d '{\"username\":\"${USER_}\",\"password\":\"${PW}\"}'"
echo "STEP 6/6  Several servers"
if [ $SCALE = 1 ]; then
  P2="${AIVD_PROXY_PORT:-8080}"
  for i in $(seq 1 60); do curl -fsS "http://localhost:${P2}/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
  T2=$(curl -fsS -X POST "http://localhost:${P2}/api/v1/auth/login" -H 'Content-Type: application/json' -d "{\"username\":\"${USER_}\",\"password\":\"${PW}\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])' 2>/dev/null || true)
  chk "sign in through the nginx proxy (port ${P2})" "[ -n \"$T2\" ]"
  GOOD=0; for i in $(seq 1 30); do curl -fsS -H "Authorization: Bearer $T2" "http://localhost:${P2}/api/v1/auth/me" >/dev/null 2>&1 && GOOD=$((GOOD+1)); done
  chk "30 of 30 requests with ONE token succeed (the token works on both servers)" "[ $GOOD = 30 ]"
  A1=$(docker compose logs app 2>/dev/null | grep -c 'auth/me'); A2=$(docker compose logs app2 2>/dev/null | grep -c 'auth/me')
  echo "     requests seen by app: $A1, by app2: $A2"
  chk "both servers received requests (nginx spreads the work)" "[ $A1 -gt 0 ] && [ $A2 -gt 0 ]"
else
  echo "  (skipped: run  ./scripts/verify_docker.sh --scale  to test two servers behind nginx)"
fi
echo; echo "RESULT: $PASS passed, $FAIL failed"; [ $FAIL = 0 ]
