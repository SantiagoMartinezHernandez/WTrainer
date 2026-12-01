#!/usr/bin/env bash
# Connect the laptop dashboard to the ROS bridge already running on the Pi.
cd "$(dirname "$0")" || exit 1
echo "Connecting to the Pi. Leave this terminal open. Ctrl+C closes the tunnel."
exec ssh -N -F tbot.ssh.conf -L "127.0.0.1:${2:-9090}:127.0.0.1:9090" "${1:-tbot-elbow}"
