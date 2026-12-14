#!/usr/bin/env bash
# Smart all-on-bot launcher:
#   1. Probes internet connectivity for 2.5s and enables Gemini Live + online Google UK TTS
#      when reachable with a valid API key, or cleanly starts in offline Vosk mode.
#   2. Optionally starts Assaf's 2-page Node-RED UI directly on the Pi (0.0.0.0:1880) when
#      .nodered_local is installed so phones and laptops connect with zero extra terminals.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

if [[ -f /opt/ros/jazzy/setup.bash ]]; then
    set +u
    source /opt/ros/jazzy/setup.bash
    set -u
fi
if [[ -f "$HOME/turtlebot3_ws/install/setup.bash" ]]; then
    set +u
    source "$HOME/turtlebot3_ws/install/setup.bash"
    set -u
fi

export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-108}"
export TURTLEBOT3_MODEL="${TURTLEBOT3_MODEL:-burger}"
export LDS_MODEL="${LDS_MODEL:-LDS-03}"
START_DASHBOARD="${START_DASHBOARD:-1}"
UI_PORT="${UI_PORT:-1880}"

if [[ -f "$REPO_DIR/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$REPO_DIR/.env"
    set +a
fi

# Locate local MediaPipe pose model if not explicitly exported
if [[ -z "${POSE_LANDMARKER_MODEL_PATH:-}" ]]; then
    for candidate in \
        "$REPO_DIR/models/pose_landmarker_lite.task" \
        "$HOME/trainerbot-elbow/models/pose_landmarker_lite.task" \
        "$HOME/.cache/mediapipe/pose_landmarker_lite.task" \
        "/tmp/pose_landmarker_lite.task"; do
        if [[ -s "$candidate" ]]; then
            export POSE_LANDMARKER_MODEL_PATH="$candidate"
            break
        fi
    done
fi

has_internet=false
if python3 -c '
import socket
s = socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=2.5)
s.close()
' >/dev/null 2>&1; then
    has_internet=true
fi

has_api_key=false
api_key="${GEMINI_API_KEY:-}"
if [[ -n "$api_key" && "$api_key" != "your_api_key_here" ]]; then
    has_api_key=true
fi

if [[ "$has_internet" == true && "$has_api_key" == true ]]; then
    export TRAINERBOT_ENABLE_GEMINI=1
    export TRAINERBOT_ENABLE_ONLINE_TTS=1
    mode_label="ONLINE (Gemini Live + Google UK TTS enabled)"
elif [[ "$has_internet" == true ]]; then
    export TRAINERBOT_ENABLE_GEMINI=0
    export TRAINERBOT_ENABLE_ONLINE_TTS=1
    mode_label="ONLINE TTS ONLY (no GEMINI_API_KEY in .env -> local Vosk voice)"
else
    export TRAINERBOT_ENABLE_GEMINI=0
    export TRAINERBOT_ENABLE_ONLINE_TTS=0
    mode_label="OFFLINE (No internet -> Vosk + cached/espeak TTS)"
fi

NODERED_PID=""
ROS_PID=""
cleanup() {
    if [[ -n "$ROS_PID" ]] && kill -0 "$ROS_PID" 2>/dev/null; then
        kill -INT "$ROS_PID" 2>/dev/null || true
        wait "$ROS_PID" 2>/dev/null || true
    fi
    if [[ -n "$NODERED_PID" ]] && kill -0 "$NODERED_PID" 2>/dev/null; then
        kill "$NODERED_PID" 2>/dev/null || true
        wait "$NODERED_PID" 2>/dev/null || true
    fi
}
trap cleanup INT TERM EXIT

LOCAL_DIR="$REPO_DIR/.nodered_local"
USER_DIR="$LOCAL_DIR"
REPORT_DIR="$REPO_DIR/outputs/reports"
UI_STATUS="Disabled (START_DASHBOARD=0)"

if [[ "$START_DASHBOARD" == "1" ]]; then
    if [[ -x "$LOCAL_DIR/node_modules/.bin/node-red" ]] && command -v node >/dev/null 2>&1; then
        mkdir -p "$USER_DIR" "$REPORT_DIR"
        node "$REPO_DIR/exercise_app/interface/join_flows.js" \
            "$REPO_DIR/exercise_app/interface/flows.json" \
            "$REPO_DIR/trainerbot_rehab/dashboard/flows.json" \
            "$USER_DIR/flows.json"

        HOST_NAME="$(hostname 2>/dev/null || echo tbot)"
        LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"

        NODE_PATH="$LOCAL_DIR/node_modules" \
        TRAINERBOT_ROS_PORT="9090" \
        TRAINERBOT_UI_HOST="0.0.0.0" \
        TRAINERBOT_UI_PORT="$UI_PORT" \
        TRAINERBOT_REPORT_DIR="$REPORT_DIR" \
        "$LOCAL_DIR/node_modules/.bin/node-red" \
            -u "$USER_DIR" \
            --port "$UI_PORT" \
            --settings "$REPO_DIR/scripts/nodered_pi_settings.js" \
            >/tmp/trainerbot_nodered.log 2>&1 &
        NODERED_PID=$!
        UI_STATUS="http://${HOST_NAME}.local:${UI_PORT}/dashboard/page1${LAN_IP:+  (or http://${LAN_IP}:${UI_PORT}/dashboard/page1)}"
    else
        UI_STATUS="Not installed on Pi yet — run once: bash scripts/start_dashboard_native.sh --install-only"
    fi
fi

echo "============================================================"
echo " TrainerBot Smart Launch (ROS_DOMAIN_ID=${ROS_DOMAIN_ID})"
echo " Network Mode: ${mode_label}"
echo " Dashboard UI: ${UI_STATUS}"
echo "============================================================"

if command -v v4l2-ctl >/dev/null 2>&1 && [[ -e /dev/video0 ]]; then
    for ctrl in \
        auto_exposure=3 \
        exposure_auto=3 \
        exposure_dynamic_framerate=1 \
        white_balance_automatic=1 \
        white_balance_temperature_auto=1 \
        backlight_compensation=1 \
        focus_automatic_continuous=1 \
        focus_auto=1; do
        v4l2-ctl -d /dev/video0 --set-ctrl="$ctrl" >/dev/null 2>&1 || true
    done
fi

ros2 launch trainerbot_rehab all_on_bot.launch.py enable_speaker:=true start_following:=false "$@" &
ROS_PID=$!
wait "$ROS_PID"
