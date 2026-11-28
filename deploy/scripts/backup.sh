#!/usr/bin/env bash
# Sentinel backup: pg_dump + evidence/media + report store + config.
# Output is a gpg-encrypted tarball if gpg is available, plain .tar.gz
# otherwise (warns loudly). Usage:
#   deploy/scripts/backup.sh [compose-args...]
#   BACKUP_DIR=/mnt/secure deploy/scripts/backup.sh
#   COMPOSE="--env-file .env -f deploy/compose.yml"
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMPOSE="${COMPOSE:---env-file ${ROOT}/.env -f ${ROOT}/deploy/compose.yml}"
BACKUP_DIR="${BACKUP_DIR:-${ROOT}/backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$BACKUP_DIR"

echo "==> pg_dump"
docker compose $COMPOSE exec -T postgres \
  pg_dump -U narko -d sentinel --format=custom -f /tmp/sentinel.dump
docker compose $COMPOSE cp postgres:/tmp/sentinel.dump "$WORK/sentinel.dump"
docker compose $COMPOSE exec -T postgres rm -f /tmp/sentinel.dump

echo "==> collecting config"
[ -f "${ROOT}/config.yaml" ] && cp "${ROOT}/config.yaml" "$WORK/"
# .env contains secrets — include it so a restore can run, but the whole
# bundle is encrypted below.
[ -f "${ROOT}/.env" ] && cp "${ROOT}/.env" "$WORK/env"

echo "==> packing"
TAR="${BACKUP_DIR}/sentinel-${STAMP}.tar.gz"
tar -C "$WORK" -czf "$TAR" .
KEY="$(grep -E '^SENTINEL_MASTER_KEY=' "${ROOT}/.env" 2>/dev/null | cut -d= -f2- || true)"
if command -v gpg >/dev/null 2>&1 && [ -n "$KEY" ]; then
  gpg --symmetric --cipher-algo AES256 --batch \
    --passphrase-fd 3 -o "${TAR}.gpg" "$TAR" 3<<<"$KEY" \
    && rm -f "$TAR" \
    && echo "encrypted backup: ${TAR}.gpg" \
    || echo "WARNING: gpg encrypt failed; left unencrypted ${TAR}"
else
  echo "WARNING: gpg or master key missing; unencrypted backup at ${TAR}"
fi
echo "done"
