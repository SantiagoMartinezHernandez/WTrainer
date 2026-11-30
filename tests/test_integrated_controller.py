"""Exercise the wheel guards with simulated messages, without opening a ROS graph."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import rclpy
except ModuleNotFoundError:
    rclpy = None
else:
    from trainerbot_rehab.robot.robot_pid_controller_node import RobotPIDControllerNode


def button(speed):
    return SimpleNamespace(linear=SimpleNamespace(x=speed), angular=SimpleNamespace(z=0.0))


@unittest.skipUnless(rclpy, "requires ROS 2 Jazzy")
class DriveTest(unittest.TestCase):
    def setUp(self):
        node = self.node = RobotPIDControllerNode.__new__(RobotPIDControllerNode)
        node.yaw_pid = Mock()
        node.dist_pid = Mock()
        node.get_logger = Mock()
        node._publish_velocity = Mock()
        node._stop_motion()
        node.follow_enabled = True
        node.stationary_exercise = False
        node.dashboard_connected = True
        node.publish_stamped = True
        node.camera_reversed = True
        node.latest_scan = None
        node.min_manual_safety = 0.25
        node.target_distance = 1.4
        node.tilt_offset_deg = 0.0
        node.count_publishers = Mock(return_value=1)
        wheel = SimpleNamespace(node_name="turtlebot3_node", topic_type="geometry_msgs/msg/TwistStamped")
        node.get_subscriptions_info_by_topic = Mock(return_value=[wheel])

    def test_held_button_expires_and_requires_release(self):
        node = self.node
        with patch("time.monotonic", return_value=10.0):
            node._manual_drive_cb(button(0.05))
            node._control_loop()
        node._publish_velocity.assert_called_with(-0.05, 0.0)  # camera-relative, robot forward
        with patch("time.monotonic", return_value=10.6):
            node._manual_drive_cb(button(0.05))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.0)
            self.assertFalse(node.follow_enabled)
            self.assertEqual(node.manual_until, 0)
            node._manual_drive_cb(button(0.0))
            node._manual_drive_cb(button(0.05))
            self.assertGreater(node.manual_until, 10.6)

    def test_early_release_and_follow_stop_cancel_manual(self):
        for stop in (lambda: self.node._manual_drive_cb(button(0.0)),
                     lambda: self.node._follow_enable_cb(SimpleNamespace(data=False))):
            self.node._manual_drive_cb(button(0.05))
            stop()
            self.assertEqual(self.node.manual_until, 0)
            self.assertFalse(self.node.follow_enabled)
            self.node._publish_velocity.assert_called_with(0.0, 0.0)

    def test_stationary_exercises_reject_drive_and_follow(self):
        for config in ({"id": "pull_up"}, {"id": "dip", "stationary": False},
                       {"id": "core_reach"}, {"id": "core_reach", "stationary": True},
                       {"id": "another_stationary_set", "stationary": True}):
            self.node._manual_drive_cb(button(0.05))
            self.node._exercise_config_cb(SimpleNamespace(data=json.dumps(config)))
            self.node._manual_drive_cb(button(0.05))
            self.node._follow_enable_cb(SimpleNamespace(data=True))
            self.assertEqual(self.node.manual_until, 0.0)
            self.assertFalse(self.node.follow_enabled)
            self.node._exercise_config_cb(SimpleNamespace(data="{}"))
            self.assertFalse(self.node.follow_enabled)
            self.node._manual_drive_cb(button(0.05))
            self.assertGreater(self.node.manual_until, 0.0)

    def test_client_or_bridge_loss_cancels_motion(self):
        node = self.node
        node._manual_drive_cb(button(0.05))
        node._client_count_cb(SimpleNamespace(data=0))
        self.assertEqual(node.manual_until, 0.0)
        self.assertFalse(node.dashboard_connected)
        node._client_count_cb(SimpleNamespace(data=1))
        node._manual_drive_cb(button(0.05))
        node.count_publishers.side_effect = lambda topic: int(topic != "/client_count")
        node._control_loop()
        self.assertEqual(node.manual_until, 0.0)
        self.assertFalse(node.dashboard_connected)

    def test_wrong_driver_or_extra_wheel_publisher_blocks_drive(self):
        self.node.count_publishers.side_effect = lambda topic: 2 if topic == "/cmd_vel" else 1
        self.node._manual_drive_cb(button(0.05))
        self.assertEqual(self.node.manual_until, 0)
        self.node.count_publishers.side_effect = None
        self.node.get_subscriptions_info_by_topic.return_value = []
        self.node._manual_drive_cb(button(0.05))
        self.assertEqual(self.node.manual_until, 0)

    def test_unknown_speeds_stop(self):
        for speed in (float("nan"), 0.4):
            self.node._manual_drive_cb(button(0.05))
            self.node._manual_drive_cb(button(speed))
            self.assertEqual(self.node.manual_until, 0)
