#!/usr/bin/env bash
# Restore a backup produced by backup.sh.
#   deploy/scripts/restore.sh <backup.tar.gz[.gpg]>
# DESTRUCTIVE: drops and recreates the sentinel database.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMPOSE="${COMPOSE:---env-file ${ROOT}/.env -f ${ROOT}/deploy/compose.yml}"
ARCHIVE="${1:?usage: restore.sh <backup.tar.gz[.gpg]>}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

case "$ARCHIVE" in
  *.gpg)
    gpg --decrypt --batch -o "$WORK/bundle.tar.gz" "$ARCHIVE"
    tar -C "$WORK" -xzf "$WORK/bundle.tar.gz"
    ;;
  *.tar.gz)
    tar -C "$WORK" -xzf "$ARCHIVE"
    ;;
  *) echo "unknown archive format"; exit 1 ;;
esac

[ -f "$WORK/sentinel.dump" ] || { echo "no sentinel.dump in archive"; exit 1; }

echo "This will DROP the sentinel database and restore the dump."
read -r -p "Continue? [y/N] " ans
[ "$ans" = "y" ] || exit 1

echo "==> stopping writers"
docker compose $COMPOSE stop core report 2>/dev/null || true

echo "==> restoring db"
docker compose $COMPOSE exec -T postgres \
  psql -U narko -d postgres -c "DROP DATABASE IF EXISTS sentinel"
docker compose $COMPOSE exec -T postgres \
  psql -U narko -d postgres -c "CREATE DATABASE sentinel OWNER narko"
docker compose $COMPOSE cp "$WORK/sentinel.dump" postgres:/tmp/sentinel.dump
docker compose $COMPOSE exec -T postgres \
  pg_restore -U narko -d sentinel --no-owner /tmp/sentinel.dump
docker compose $COMPOSE exec -T postgres rm -f /tmp/sentinel.dump

echo "==> restoring artifacts"
[ -d "$WORK/evidence" ] && docker compose $COMPOSE cp "$WORK/evidence" core:/app/ 2>/dev/null || true
[ -d "$WORK/report_data" ] && docker compose $COMPOSE cp "$WORK/report_data" report:/data 2>/dev/null || true
[ -f "$WORK/config.yaml" ] && cp "$WORK/config.yaml" "${ROOT}/config.yaml"
# .env is NOT auto-restored — it may contain a different master key than
# the archive's ciphertexts were wrapped with; restore it manually if needed.

echo "==> restarting"
docker compose $COMPOSE up -d core report
echo "done"
