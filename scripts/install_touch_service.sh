#!/usr/bin/env bash
# Install and enable the capacitive touch button systemd service on the Raspberry Pi
# so TrainerBot boots straight into plug-and-play touch-to-start mode.
# Usage: bash scripts/install_touch_service.sh [--entrance]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_HOME="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
TARGET_HOME="${TARGET_HOME:-/home/${TARGET_USER}}"
EXTRA_FLAG="${1:-}"

if [[ -n "$EXTRA_FLAG" && "$EXTRA_FLAG" != "--entrance" ]]; then
    echo "Usage: bash scripts/install_touch_service.sh [--entrance]" >&2
    exit 2
fi

SERVICE_FILE="/etc/systemd/system/trainerbot-touch.service"
echo "Installing ${SERVICE_FILE} for user '${TARGET_USER}' (HOME=${TARGET_HOME})..."

sudo tee "$SERVICE_FILE" >/dev/null <<EOF
[Unit]
Description=TrainerBot Capacitive Touch Plug-and-Play Launcher
After=network-online.target sound.target
Wants=network-online.target

[Service]
Type=simple
User=${TARGET_USER}
Group=${TARGET_USER}
SupplementaryGroups=gpio audio video dialout
Environment="HOME=${TARGET_HOME}"
WorkingDirectory=${REPO_DIR}
ExecStart=/usr/bin/python3 ${SCRIPT_DIR}/touch_launcher.py ${EXTRA_FLAG}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable trainerbot-touch.service
sudo systemctl restart trainerbot-touch.service

echo "Service installed and started!"
echo "Check status: sudo systemctl status trainerbot-touch.service"
echo "View logs:    journalctl -u trainerbot-touch.service -f"
echo "Launch log:   tail -f /tmp/trainerbot_touch_launch.log"
