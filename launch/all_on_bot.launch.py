"""Robot-side launch for the Raspberry Pi. The laptop dashboard uses an SSH tunnel.
  1. turtlebot3_bringup/robot.launch.py (OpenCR wheels + LiDAR)
  2. usb_cam_node_exe (/image_raw/compressed)
  3. robot_pid_controller_node (20 Hz PID, bidirectional LiDAR distance, Safety Grid)
  4. servo_node (50 Hz smooth PWM/Dynamixel tilt + startup sweep)
  5. mic_node (INMP441 I2S PCM capture + software gain)
  6. speaker_node (ALSA / 3.5 mm / MAX98357A speaker on Pi)
  7. vision_pose_node (MediaPipe Pose on Pi)
  8. rehab_coach_node (exercise selection and guided coaching) + exercise_node (bar exercises)
  9. gemini_live_node (local Vosk speech recognition by default)
 10. rosbridge_websocket + rosapi_node (loopback port 9090)
"""

import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    # Reuse the same hardware launch in the Pi-only and split configurations.
    hardware = IncludeLaunchDescription(PythonLaunchDescriptionSource(
        os.path.join(get_package_share_directory("trainerbot_rehab"), "launch", "robot_bringup.launch.py")
    ))
    enable_speaker_arg = DeclareLaunchArgument("enable_speaker", default_value="true")
    enable_vision_arg = DeclareLaunchArgument("enable_vision", default_value="true")

    camera_python = os.environ.get("TRAINERBOT_VISION_PYTHON")
    camera_env = {"LD_LIBRARY_PATH": os.pathsep.join(filter(None, (
        os.environ.get("TRAINERBOT_VISION_LIBS"), os.environ.get("LD_LIBRARY_PATH"),
    )))}

    vision_pose_node = Node(
        package="trainerbot_rehab",
        executable="vision_pose_node",
        prefix=camera_python,
        additional_env=camera_env,
        name="vision_pose_node",
        output="screen",
        respawn=True,
        respawn_delay=2.0,
        condition=IfCondition(LaunchConfiguration("enable_vision")),
    )

    exercise_node = Node(
        package="trainerbot_rehab",
        executable="exercise_node",
        prefix=camera_python,
        additional_env=camera_env,
        output="screen",
        respawn=True,
        respawn_delay=2.0,
        condition=IfCondition(LaunchConfiguration("enable_vision")),
    )

    rehab_coach_node = Node(
        package="trainerbot_rehab",
        executable="rehab_coach_node",
        name="rehab_coach_node",
        output="screen",
    )

    gemini_live_node = Node(
        package="trainerbot_rehab",
        executable="gemini_live_node",
        name="gemini_live_node",
        output="screen",
    )

    rosbridge_node = Node(
        package="rosbridge_server",
        executable="rosbridge_websocket",
        name="rosbridge_websocket",
        output="screen",
        parameters=[{
            "port": 9090, "address": "127.0.0.1",
            # Tornado checks the timeout before sending its first periodic ping.
            "websocket_ping_interval": 5.0, "websocket_ping_timeout": 20.0,
        }],
    )

    rosapi_node = Node(
        package="rosapi",
        executable="rosapi_node",
        name="rosapi",
        output="screen",
    )

    return LaunchDescription([
        enable_speaker_arg,
        enable_vision_arg,
        hardware,
        vision_pose_node,
        exercise_node,
        rehab_coach_node,
        gemini_live_node,
        rosbridge_node,
        rosapi_node,
    ])
