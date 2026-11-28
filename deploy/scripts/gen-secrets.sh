#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${ROOT}/.env"

if [ ! -f "$ENV_FILE" ]; then
  cp "${ROOT}/.env.example" "$ENV_FILE"
fi

generate_secret() {
  openssl rand -hex 32
}

update_or_append() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" "$ENV_FILE"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
  else
    echo "${key}=${value}" >> "$ENV_FILE"
  fi
}

MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-$(generate_secret)}"
MASTER_KEY="${MASTER_KEY:-$(generate_secret)}"

update_or_append "MINIO_ROOT_PASSWORD" "$MINIO_ROOT_PASSWORD"
update_or_append "SENTINEL_MASTER_KEY" "$MASTER_KEY"

INTERNAL_TOKEN="${INTERNAL_TOKEN:-$(generate_secret)}"
REPORT_CONTACT_KEY="${REPORT_CONTACT_KEY:-$(generate_secret)}"
update_or_append "INTERNAL_TOKEN" "$INTERNAL_TOKEN"
update_or_append "REPORT_CONTACT_KEY" "$REPORT_CONTACT_KEY"

echo "Secrets written to ${ENV_FILE}. Do not commit this file."
