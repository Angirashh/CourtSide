#!/usr/bin/env bash
# Idempotent host setup for the Lightsail API server (docs/deployment_aws.md WI-4). Run as root
# (or with sudo) on a fresh Ubuntu 24.04 LTS Lightsail instance. Safe to re-run -- every step
# checks whether it already happened before doing anything.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Angirashh/tournament_organiser.git}"
APP_DIR="/opt/courtside"
SWAPFILE="/swapfile"
SWAP_SIZE_GB=2

echo "== Swapfile (${SWAP_SIZE_GB}G, swappiness=10) =="
if [ -f "$SWAPFILE" ]; then
  echo "   already exists, skipping"
else
  fallocate -l "${SWAP_SIZE_GB}G" "$SWAPFILE"
  chmod 600 "$SWAPFILE"
  mkswap "$SWAPFILE"
  swapon "$SWAPFILE"
  echo "$SWAPFILE none swap sw 0 0" >> /etc/fstab
fi
if ! grep -q "^vm.swappiness" /etc/sysctl.d/99-courtside.conf 2>/dev/null; then
  echo "vm.swappiness=10" >> /etc/sysctl.d/99-courtside.conf
  sysctl -p /etc/sysctl.d/99-courtside.conf
fi

echo "== Docker Engine + Compose plugin =="
if command -v docker >/dev/null 2>&1; then
  echo "   docker already installed, skipping"
else
  apt-get update
  apt-get install -y ca-certificates curl gnupg
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091
  . /etc/os-release
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

echo "== unattended-upgrades =="
apt-get install -y unattended-upgrades
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== /opt/courtside checkout =="
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  git clone "$REPO_URL" "$APP_DIR"
fi

echo "== deploy/.env =="
ENV_FILE="$APP_DIR/deploy/.env"
if [ -f "$ENV_FILE" ]; then
  echo "   already exists, leaving it alone"
else
  touch "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "   created empty $ENV_FILE (mode 600) -- copy real values in from deploy/.env.example"
fi

echo "Done. Next: fill in $ENV_FILE, then from $APP_DIR run:"
echo "  docker compose -f deploy/docker-compose.prod.yml up -d"
