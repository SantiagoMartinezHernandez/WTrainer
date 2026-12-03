#!/usr/bin/env bash
# Zero-Docker launcher for the 2-page Node-RED dashboard (Assaf Page 1 + Santi Page 2)
# with optional SSH tunnel or LAN-wide hosting (--lan) and offline pre-install (--install-only).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

PI_IP=""
PI_USER="ubuntu"
UI_PORT="1880"
ROS_PORT="9090"
LAN_MODE=false
INSTALL_ONLY=false

usage() {
    cat <<'EOF'
Usage: bash scripts/start_dashboard_native.sh [options]
  --pi <IP>          Open SSH tunnel (127.0.0.1:<ros-port> -> <IP>:9090) automatically
  --user <USER>      SSH user on the Pi (default: ubuntu)
  --port <PORT>      Node-RED dashboard HTTP port (default: 1880)
  --ros-port <PORT>  Local rosbridge WebSocket port (default: 9090)
  --lan              Bind Node-RED on 0.0.0.0 so any phone/laptop on the Wi-Fi can connect
  --install-only     Install local Node-RED packages and build flows.json, then exit
  -h, --help         Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --pi)
            PI_IP="${2:-}"
            shift 2
            ;;
        --user)
            PI_USER="${2:-ubuntu}"
            shift 2
            ;;
        --port)
            UI_PORT="${2:-1880}"
            shift 2
            ;;
        --ros-port)
            ROS_PORT="${2:-9090}"
            shift 2
            ;;
        --lan)
            LAN_MODE=true
            shift
            ;;
        --install-only)
            INSTALL_ONLY=true
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
    cat >&2 <<'EOF'
[ERROR] Node.js and npm are required to run Node-RED without Docker.
Install them in Ubuntu with:
  sudo apt update && sudo apt install -y nodejs npm
EOF
    exit 1
fi

LOCAL_DIR="$REPO_DIR/.nodered_local"
USER_DIR="$LOCAL_DIR/user"
REPORT_DIR="$REPO_DIR/outputs/reports"
mkdir -p "$LOCAL_DIR" "$USER_DIR" "$REPORT_DIR"

# Install pinned Node-RED + plugins once inside .nodered_local (zero Docker needed)
if [[ ! -x "$LOCAL_DIR/node_modules/.bin/node-red" ]] \
   || [[ ! -d "$LOCAL_DIR/node_modules/pdf-lib" ]] \
   || [[ ! -d "$LOCAL_DIR/node_modules/@flowfuse/node-red-dashboard" ]] \
   || [[ ! -d "$LOCAL_DIR/node_modules/node-red-contrib-ros2-suite" ]]; then
    echo "Installing Node-RED and dashboard packages into .nodered_local (first run only)..."
    npm install --prefix "$LOCAL_DIR" --no-audit --no-fund \
        node-red@4 \
        @flowfuse/node-red-dashboard@1.34.1 \
        node-red-contrib-ros2-suite@0.2.0 \
        pdf-lib@1.17.1
fi

# Merge Assaf Page 1 + Santi Page 2 using Assaf's unmodified join_flows.js
node "$REPO_DIR/exercise_app/interface/join_flows.js" \
    "$REPO_DIR/exercise_app/interface/flows.json" \
    "$REPO_DIR/trainerbot_rehab/dashboard/flows.json" \
    "$USER_DIR/flows.json"

if [[ "$INSTALL_ONLY" == true ]]; then
    echo "Node-RED packages and merged flows.json are installed and ready in ${LOCAL_DIR}."
    exit 0
fi

TUNNEL_PID=""
cleanup() {
    if [[ -n "$TUNNEL_PID" ]] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
        echo ""
        echo "Closing SSH tunnel (PID $TUNNEL_PID)..."
        kill "$TUNNEL_PID" 2>/dev/null || true
        wait "$TUNNEL_PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

if [[ -n "$PI_IP" ]]; then
    echo "Opening SSH tunnel to ${PI_USER}@${PI_IP} (127.0.0.1:${ROS_PORT} -> 127.0.0.1:9090)..."
    ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 -o ServerAliveCountMax=3 \
        -L "127.0.0.1:${ROS_PORT}:127.0.0.1:9090" "${PI_USER}@${PI_IP}" &
    TUNNEL_PID=$!
    sleep 1
    if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
        echo "[ERROR] SSH tunnel failed to stay open. Verify Pi IP, Wi-Fi, and SSH credentials." >&2
        exit 1
    fi
fi

export NODE_PATH="$LOCAL_DIR/node_modules"
export TRAINERBOT_ROS_PORT="$ROS_PORT"
export TRAINERBOT_REPORT_DIR="$REPORT_DIR"

SETTINGS_FILE="$REPO_DIR/exercise_app/interface/settings.js"
if [[ "$LAN_MODE" == true ]]; then
    SETTINGS_FILE="$REPO_DIR/scripts/nodered_pi_settings.js"
    export TRAINERBOT_UI_HOST="0.0.0.0"
    export TRAINERBOT_UI_PORT="$UI_PORT"
fi

echo "============================================================"
echo " TrainerBot Dashboard (Native Node-RED — No Docker)"
if [[ "$LAN_MODE" == true ]]; then
    HOST_NAME="$(hostname 2>/dev/null || echo tbot)"
    LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    echo " Phone/Laptop Page 1:      http://${HOST_NAME}.local:${UI_PORT}/dashboard/page1"
    if [[ -n "$LAN_IP" ]]; then
        echo " Direct IP Page 1:         http://${LAN_IP}:${UI_PORT}/dashboard/page1"
    fi
    echo " Guided Rehab (Page 2):    /dashboard/santi"
else
    echo " Assaf Exercises (Page 1): http://127.0.0.1:${UI_PORT}/dashboard/page1"
    echo " Santi Guided   (Page 2):  http://127.0.0.1:${UI_PORT}/dashboard/santi"
fi
echo " Reports saved to:         ${REPORT_DIR}"
echo " Press Ctrl+C to stop dashboard${PI_IP:+ and SSH tunnel}."
echo "============================================================"

"$LOCAL_DIR/node_modules/.bin/node-red" \
    -u "$USER_DIR" \
    --port "$UI_PORT" \
    --settings "$SETTINGS_FILE"
