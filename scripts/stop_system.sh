#!/usr/bin/env bash
# Gracefully stop TrainerBot ROS 2 nodes and TurtleBot3 LiDAR / wheel drivers on the Pi.
# Note: Pressing Ctrl+C in the launch, tunnel, or dashboard terminals also stops them cleanly.

echo "Stopping TrainerBot nodes and LiDAR drivers on the Pi..."
echo "(Tip: Ctrl+C in the launch, dashboard, or tunnel terminals also stops each process.)"

PATTERNS=(
    "all_on_bot.launch.py"
    "robot_bringup.launch.py"
    "laptop_brain.launch.py"
    "turtlebot3_bringup"
    "turtlebot3_ros"
    "single_coin_d4_node"
    "ld08_driver"
    "hlds_laser_publisher"
    "robot_state_publisher"
    "usb_cam_node_exe"
    "robot_pid_controller_node"
    "servo_node"
    "mic_node"
    "speaker_node"
    "vision_pose_node"
    "exercise_node"
    "rehab_coach_node"
    "gemini_live_node"
    "rosbridge_websocket"
    "rosapi_node"
    "nodered_pi_settings.js"
    "node-red"
)

send_signal() {
    local sig="$1"
    for pat in "${PATTERNS[@]}"; do
        pkill "-${sig}" -f "$pat" 2>/dev/null || true
    done
}

# Publish zero velocity briefly if ROS 2 CLI is sourced so wheels stop before teardown
if command -v ros2 >/dev/null 2>&1; then
    timeout 2s ros2 topic pub --once /cmd_vel geometry_msgs/msg/Twist \
        "{linear: {x: 0.0, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}" \
        >/dev/null 2>&1 || true
fi

send_signal INT
sleep 1.5
send_signal TERM
sleep 1.0
send_signal KILL

echo "TrainerBot processes and LiDAR motor stopped."
