#!/usr/bin/env bash
# Smart all-on-bot launcher: probes internet connectivity for 2.5s and enables
# Gemini Live + online Google UK TTS when reachable with a valid API key, or
# cleanly starts in offline Vosk + local/cached TTS mode (e.g. on ProFab).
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

echo "============================================================"
echo " TrainerBot Smart Launch (ROS_DOMAIN_ID=${ROS_DOMAIN_ID})"
echo " Network Mode: ${mode_label}"
echo "============================================================"

exec ros2 launch trainerbot_rehab all_on_bot.launch.py enable_speaker:=true start_following:=false "$@"
