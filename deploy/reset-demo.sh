#!/usr/bin/env bash
# Reset the public demo data to its baseline (60 synthetic players,
# visitor-created data removed). Intended to run daily from the
# systemd timer in deploy/systemd/, but safe to run manually:
#
#   bash deploy/reset-demo.sh
#
# Deployment directory: defaults to this repository's root (the parent
# of deploy/). Override with GAME_DEMO_DEPLOY_DIR if the checkout
# lives elsewhere, e.g. in the systemd unit.
#
# Logs only timestamps and success/failure -- never environment values
# or secrets. Exits nonzero on failure so systemd marks the unit
# failed.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="${GAME_DEMO_DEPLOY_DIR:-$(dirname "$SCRIPT_DIR")}"
LOCK_FILE="${GAME_DEMO_RESET_LOCK:-/tmp/game-demo-reset.lock}"

log() {
    printf '%s [reset-demo] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"
}

# Prevent overlapping runs (timer firing while a manual reset is in
# progress). A skipped run is not a failure: the next scheduled reset
# restores the baseline anyway.
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    log "another reset is already running; skipping"
    exit 0
fi

cd "$DEPLOY_DIR"

if [[ ! -f .env.demo ]]; then
    log "FAILED: .env.demo not found in $DEPLOY_DIR"
    exit 1
fi

COMPOSE=(docker compose --env-file .env.demo
    -f compose.demo.yaml -f compose.public.yaml)

log "starting demo data reset"
if ! "${COMPOSE[@]}" exec -T api \
    python -m app.cli reset-demo-data --confirm-demo-reset; then
    log "FAILED: reset-demo-data command failed"
    exit 1
fi

# The API publishes no host port in the public deployment, so check
# health from inside the api container (same probe as its compose
# healthcheck) instead of curling localhost.
if ! "${COMPOSE[@]}" exec -T api python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"; then
    log "FAILED: API health check failed after reset"
    exit 1
fi

log "reset complete; API healthy"
