#!/usr/bin/env bash
# Run on the Pi, in a terminal with the integrated ROS workspace sourced.
# For a base driver that is already running: add bringup_base:=false.
set -e
if [[ ${1:-} == local ]]; then shift; fi
if [[ $# -gt 0 && $1 != *:=* ]]; then
    echo "Run on the Pi: bash scripts/start_bot_standalone.sh [ROS launch arguments]" >&2
    exit 2
fi
exec ros2 launch trainerbot_rehab all_on_bot.launch.py "$@"
