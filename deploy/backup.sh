#!/usr/bin/env bash
# Back up the public demo database with pg_dump.
#
#   bash deploy/backup.sh
#
# Writes a timestamped, gzipped dump to backups/ under the deployment
# directory (gitignored) and deletes dumps older than
# GAME_DEMO_BACKUP_RETENTION_DAYS (default 14). Copy dumps off the
# host regularly -- a backup that only lives on the same disk is not
# a backup. See deploy/RUNBOOK.zh-TW.md for the .env.demo secure-copy
# and Lightsail snapshot parts of the backup routine; this script
# deliberately does not copy secrets anywhere.
#
# Deployment directory: defaults to this repository's root; override
# with GAME_DEMO_DEPLOY_DIR.
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="${GAME_DEMO_DEPLOY_DIR:-$(dirname "$SCRIPT_DIR")}"
RETENTION_DAYS="${GAME_DEMO_BACKUP_RETENTION_DAYS:-14}"
LOCK_FILE="${GAME_DEMO_BACKUP_LOCK:-/tmp/game-demo-backup.lock}"

log() {
    printf '%s [backup] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"
}

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    log "another backup is already running; skipping"
    exit 0
fi

cd "$DEPLOY_DIR"

if [[ ! -f .env.demo ]]; then
    log "FAILED: .env.demo not found in $DEPLOY_DIR"
    exit 1
fi

COMPOSE=(docker compose --env-file .env.demo
    -f compose.demo.yaml -f compose.public.yaml)

mkdir -p backups
TIMESTAMP="$(date '+%Y%m%d-%H%M%S')"
TARGET="backups/game-demo-${TIMESTAMP}.sql.gz"
TMP_TARGET="${TARGET}.tmp"

# POSTGRES_USER / POSTGRES_DB are read inside the db container, so no
# credentials pass through this script or its logs. Write to a temp
# file first so a failed dump never leaves a truncated backup that
# looks complete.
log "starting database backup"
if ! "${COMPOSE[@]}" exec -T db sh -c \
    'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    | gzip >"$TMP_TARGET"; then
    rm -f "$TMP_TARGET"
    log "FAILED: pg_dump failed"
    exit 1
fi
mv "$TMP_TARGET" "$TARGET"
chmod 600 "$TARGET"
log "backup written: $TARGET"

find backups -maxdepth 1 -name 'game-demo-*.sql.gz' \
    -mtime +"$RETENTION_DAYS" -delete
log "retention applied: kept last ${RETENTION_DAYS} days"
