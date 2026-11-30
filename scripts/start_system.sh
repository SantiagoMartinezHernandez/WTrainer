#!/usr/bin/env bash
# Optional split mode. Run the matching half in a sourced terminal on each machine.
set -e
case "${1:-}" in
    robot)  launch_file=robot_bringup.launch.py ;;
    laptop) launch_file=laptop_brain.launch.py ;;
    *) echo "Usage: bash scripts/start_system.sh robot|laptop [ROS launch arguments]" >&2; exit 2 ;;
esac
shift
exec ros2 launch trainerbot_rehab "$launch_file" "$@"
