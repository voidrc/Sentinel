#!/usr/bin/env bash
# Sentinel host setup for CachyOS (Arch). Installs Docker, hardens the
# host for evidence handling, generates secrets, and lays out dirs.
#
# Run once per host:  deploy/scripts/cachyos-setup.sh
# Optional:           SKIP_GPU=1 (no nvidia install)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

echo "==> system packages"
sudo pacman -Syu --noconfirm
sudo pacman -S --noconfirm docker docker-compose ufw age
if [ "${SKIP_GPU:-0}" != "1" ]; then
  sudo pacman -S --noconfirm nvidia-utils nvidia-container-toolkit || true
  sudo nvidia-ctk runtime configure --runtime=docker || true
fi

echo "==> docker"
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

echo "==> firewall (edge only)"
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 80/tcp   # caddy
sudo ufw allow 443/tcp  # caddy (tls deployments)
# Admin/report/front-page ports are bound to the docker bridge only via
# caddy; nothing else publishes to the host.
sudo ufw --force enable || true

echo "==> workspace layout"
mkdir -p "${ROOT}/sessions" "${ROOT}/logs" \
         "${ROOT}/backups" "${ROOT}/media"
chmod 700 "${ROOT}/sessions" "${ROOT}/backups"

if [ ! -f "${ROOT}/.env" ]; then
  cp "${ROOT}/.env.example" "${ROOT}/.env"
  echo "    created .env from .env.example"
fi
"${ROOT}/deploy/scripts/gen-secrets.sh"
chmod 600 "${ROOT}/.env"

cat <<'EOF'

Setup complete.

Next steps:
  - log out/in for the docker group to take effect
  - LUKS: back up to an encrypted volume —
      sudo cryptsetup luksFormat /dev/<part>
      sudo cryptsetup open /dev/<part> sentinel-backups
      sudo mkfs.ext4 /dev/mapper/sentinel-backups
      sudo mount /dev/mapper/sentinel-backups /mnt/secure
      BACKUP_DIR=/mnt/secure make backup
  - deploy: make migrate && make up
EOF
