#!/usr/bin/env bash
# ONE-TIME SETUP of the AI Fake Data Detection App (Mac / Linux / WSL). Checks what is already installed,
# installs only what is missing, creates the admin account and starts the app in your browser.
# Usage: ./scripts/setup_app.sh [--download-models] [--deploy] [--no-launch] [--yes] [--admin NAME] [--port N]
source "$(dirname "$0")/common.sh"
YES=0; DL=1; DEPLOY=0; LAUNCH=1; ADMIN=""; PORT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1 ;; --download-models) DL=1 ;; --skip-models) DL=0 ;; --deploy) DEPLOY=1 ;; --no-launch) LAUNCH=0 ;;
    --admin) ADMIN="$2"; shift ;; --port) PORT="$2"; shift ;;
  esac; shift
done
confirm() { [ "$YES" = 1 ] && return 0; read -r -p "$1 [y/N] " r; [[ "$r" =~ ^[Yy] ]]; }
find_python() {
  # Any installed Python 3.10 or newer (3.14 included). Tested versions are tried first.
  for c in python3.11 python3.12 python3.13 python3.14 python3.10 python3 python; do
    if command -v "$c" >/dev/null 2>&1; then
      v=$("$c" -c 'import sys; print("%d %d" % sys.version_info[:2])' 2>/dev/null || true)
      set -- $v
      if [ "${1:-0}" = 3 ] && [ "${2:-0}" -ge 10 ] 2>/dev/null; then echo "$c"; return 0; fi
    fi
  done
  return 1
}

show() {  # name present detail
  if [ "$2" = 1 ]; then printf '\033[32m  %-30s %-18s %s\033[0m\n' "$1" "already installed" "$3"
  else printf '\033[33m  %-30s %-18s %s\033[0m\n' "$1" "not found" "$3"; fi
}
venv_ok() { [ -x "$VENV_PY" ] && "$VENV_PY" -c "import sys" >/dev/null 2>&1; }

step "STEP 1/7  Checking what is already on this computer"
PY=$(find_python || true)
HAVE_BREW=0; command -v brew >/dev/null 2>&1 && HAVE_BREW=1
HAVE_APT=0; command -v apt-get >/dev/null 2>&1 && HAVE_APT=1
HAVE_VENV=0; venv_ok && HAVE_VENV=1
show "Python 3.10 or newer" "$([ -n "$PY" ] && echo 1 || echo 0)" "$([ -n "$PY" ] && "$PY" --version 2>&1 || echo needed)"
if [ "$(uname)" = "Darwin" ]; then show "Homebrew (Mac installer)" "$HAVE_BREW" "used only if Python must be installed"
else show "apt (Linux installer)" "$HAVE_APT" "used only if Python must be installed"; fi
show "Project environment (.venv)" "$HAVE_VENV" ""
FREE_GB=$(df -Pk "$PROJECT_ROOT" | awk 'NR==2 {printf "%.1f", $4/1048576}')
printf '  %-30s %s GB free (about 8 GB needed, more for big datasets)\n' "Disk space" "$FREE_GB"
if awk "BEGIN{exit !($FREE_GB < 8)}"; then warn "Only $FREE_GB GB free - free up space first."; fi

step "STEP 2/7  Python"
if [ -n "$PY" ]; then
  ok "$("$PY" --version 2>&1) is already installed - skipping"
else
  if [ "$(uname)" = "Darwin" ] && [ "$HAVE_BREW" = 1 ]; then
    confirm "Python 3.12 is not installed. Install it with Homebrew now?" && brew install python@3.12
  elif [ "$HAVE_APT" = 1 ]; then
    confirm "Python 3 is not installed. Install it with apt (asks for your password)?" && \
      sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip libsndfile1
  fi
  PY=$(find_python || true)
  [ -z "$PY" ] && { fail "Install Python 3.10+ (Mac: python.org or 'brew install python@3.12'; Ubuntu: 'sudo apt install python3 python3-venv'), then run this again."; exit 1; }
  ok "Installed $("$PY" --version 2>&1)"
fi

step "STEP 3/7  Project environment (.venv)"
if [ "$HAVE_VENV" = 1 ]; then ok ".venv already exists and works - skipping"
else
  [ -d .venv ] && { warn ".venv exists but is broken - recreating it"; rm -rf .venv; }
  "$PY" -m venv .venv || { fail "Could not create .venv (Ubuntu: sudo apt install python3-venv)"; exit 1; }
  ok ".venv created"
fi

step "STEP 4/7  Python libraries (only missing or outdated ones are installed)"
run_py tools/check_requirements.py --install
[ "$DEPLOY" = 1 ] && run_py -m pip install -r requirements-deploy.txt

step "STEP 5/7  Folders"
MADE=0
for d in data/raw data/datasets data/manifests secrets models model_store \
         outputs/reports outputs/runs workspace/projects server_data; do
  [ -d "$d" ] || { mkdir -p "$d"; MADE=$((MADE+1)); }
done
ok "$MADE missing folders created"

step "STEP 6/7  Health check (libraries load, settings, models)"
if [ "$DL" = 1 ]; then run_py tools/check_setup.py --download-models; else run_py tools/check_setup.py; fi

step "STEP 7/7  Admin account"
if "$VENV_PY" -m server.manage has-users; then ok "An account already exists - skipping (add more users in the app)"
else
  echo "Create the first admin account (you will use it to sign in to the app)."
  if [ -n "$ADMIN" ]; then run_py -m server.manage create-admin --username "$ADMIN"; else run_py -m server.manage create-admin; fi
fi

echo; ok "Setup complete."
if [ "$LAUNCH" = 1 ]; then
  if [ -n "$PORT" ]; then exec bash "$PROJECT_ROOT/scripts/start_app.sh" --port "$PORT"; else exec bash "$PROJECT_ROOT/scripts/start_app.sh"; fi
else
  echo "  Start the app any time with:  ./scripts/start_app.sh"
fi
