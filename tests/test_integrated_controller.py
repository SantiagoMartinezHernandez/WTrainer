"""Exercise the wheel guards with simulated messages, without opening a ROS graph."""

import json
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import rclpy
except ModuleNotFoundError:
    rclpy = None
else:
    from builtin_interfaces.msg import Time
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
        node.follow_enabled = False
        node.follow_active_pub = Mock()
        node._stop_motion()
        node.follow_enabled = True
        node.stationary_exercise = False
        node.dashboard_connected = True
        node.publish_stamped = True
        node.camera_reversed = True
        node.latest_scan = None
        node.watchdog_timeout = 1.8
        node.active_session_id = None
        node.tilt_pid = Mock()
        node.detected_pub = Mock()
        node.min_manual_safety = 0.25
        node.target_distance = 1.4
        node.tilt_offset_deg = 0.0
        node.count_publishers = Mock(return_value=1)
        wheel = SimpleNamespace(node_name="turtlebot3_node", topic_type="geometry_msgs/msg/TwistStamped")
        node.get_subscriptions_info_by_topic = Mock(return_value=[wheel])

    def test_each_click_gives_a_camera_relative_step_then_stops(self):
        node = self.node
        node.follow_enabled = False
        with patch("time.monotonic", return_value=10.0):
            node._manual_drive_cb(button(0.1))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.1, 0.0)
            self.assertEqual(node.manual_until, 10.6)
        with patch("time.monotonic", return_value=10.7):
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.0)
            self.assertEqual(node.manual_until, 0)
            node._manual_drive_cb(button(-0.1))  # No release or Stop is needed between clicks.
            node._control_loop()
            node._publish_velocity.assert_called_with(-0.1, 0.0)

    def test_drive_stop_and_follow_pause_cancel_manual(self):
        for stop in (lambda: self.node._manual_drive_cb(button(0.0)),
                     lambda: self.node._follow_enable_cb(SimpleNamespace(data=False))):
            self.node._manual_drive_cb(button(0.05))
            stop()
            self.assertEqual(self.node.manual_until, 0)
            self.assertFalse(self.node.follow_enabled)
            self.node._publish_velocity.assert_called_with(0.0, 0.0)

    def test_page_one_uses_chassis_axes_and_stops_after_release_or_lost_refresh(self):
        node = self.node
        node.get_clock = Mock()
        node.get_clock.return_value.now.return_value.to_msg.return_value = Time()
        node.cmd_vel_pub = Mock()
        node._publish_velocity = RobotPIDControllerNode._publish_velocity.__get__(node)
        def wheels():
            msg = node.cmd_vel_pub.publish.call_args.args[0]
            return msg.twist.linear.x, msg.twist.angular.z

        for reversed_camera in (False, True):
            node.camera_reversed = reversed_camera
            for forward, turn in ((0.1, 0.0), (-0.1, 0.0), (0.0, 0.45), (0.0, -0.45)):
                node.follow_enabled = True
                request = button(forward)
                request.angular.z = turn
                with patch("time.monotonic", return_value=12.0):
                    node._base_drive_cb(request)
                    node._control_loop()
                    self.assertEqual(wheels(), (forward, turn))
                    self.assertFalse(node.follow_enabled)
                with patch("time.monotonic", return_value=12.3):
                    node._base_drive_cb(request)
                with patch("time.monotonic", return_value=12.7):
                    node._control_loop()
                    self.assertEqual(wheels(), (forward, turn))
                with patch("time.monotonic", return_value=13.0):
                    node._control_loop()
                    self.assertEqual(wheels(), (0.0, 0.0))
                    node._base_drive_cb(request)
                    node._base_drive_cb(button(0.0))
                    self.assertEqual(wheels(), (0.0, 0.0))
                    self.assertEqual(node.manual_until, 0.0)

    def test_page_one_obstacles_are_checked_on_the_commanded_chassis_side(self):
        node = self.node
        for reversed_camera in (False, True):
            node.camera_reversed = reversed_camera
            for bearing, blocked in ((0.0, 0.1), (math.pi, -0.1)):
                node.latest_scan = SimpleNamespace(ranges=[0.2], angle_min=bearing,
                    angle_increment=0.01, range_min=0.1, range_max=4.0)
                with patch("time.monotonic", return_value=10.0):
                    node.last_scan_time = 10.0
                    node._base_drive_cb(button(blocked))
                    node._control_loop()
                    node._publish_velocity.assert_called_with(0.0, 0.0)
                    node._base_drive_cb(button(-blocked))
                    node._control_loop()
                    camera_speed = blocked if reversed_camera else -blocked
                    node._publish_velocity.assert_called_with(camera_speed, 0.0)

    def test_stationary_exercises_reject_drive_and_follow(self):
        for config in ({"id": "pull_up", "stationary": True},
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

    def test_santi_follow_resumes_after_click_but_no_lidar_prevents_translation(self):
        node = self.node
        node.person_detected = True
        node.target_mid_x = 0.2
        node.last_obs_time = 10.0
        node.person_distance = 0.8
        node.target_shoulder_width = 0.4
        node.target_sw_max = 0.28
        node.yaw_pid.update.return_value = 0.2
        node.latest_scan = SimpleNamespace(ranges=[])
        node.last_scan_time = 8.3
        with patch("time.monotonic", return_value=10.0):
            node._manual_drive_cb(button(0.1))
            node._control_loop()
        with patch("time.monotonic", return_value=10.7):
            node._control_loop()
            self.assertTrue(node.follow_enabled)
            self.assertIsNone(node.person_distance)
            self.assertIsNone(node.latest_scan)
            node._publish_velocity.assert_called_with(0.0, 0.2)

    def test_shoulder_target_steers_tilt_and_yaw_and_stops_when_frames_stall(self):
        node = self.node
        node._exercise_config_cb(SimpleNamespace(data='{"id":"pull_up","session_id":"set"}'))
        node.tilt_pub = Mock()
        node.current_tilt = node._last_tilt_time = node._last_published_tilt = 0.0
        node.y_grid_min, node.y_grid_max = 0.32, 0.68
        node.tilt_cooldown_sec, node.tilt_step_gain, node.tilt_max_step_deg = 0.8, 18.0, 5.0
        node.yaw_pid.update.return_value = 0.2
        target = SimpleNamespace(data='{"session_id":"set","detected":true,"mid_x":0.2,"mid_y":0.1}')
        with patch("time.monotonic", return_value=10.0):
            node._observation_cb(target)
            self.assertGreater(node.tilt_pub.publish.call_args.args[0].data, 0)
            node._follow_enable_cb(SimpleNamespace(data=True))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.2)
            node._follow_enable_cb(SimpleNamespace(data=False))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.0)
            node._follow_enable_cb(SimpleNamespace(data=True))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.2)
        with patch("time.monotonic", return_value=12.0):
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.0)

    def test_manual_forward_obeys_lidar_in_camera_direction(self):
        node = self.node
        node.latest_scan = SimpleNamespace(ranges=[0.20], angle_min=math.pi, angle_increment=0.01,
                                           range_min=0.1, range_max=4.0)
        with patch("time.monotonic", return_value=10.0):
            node.last_scan_time = 10.0
            node._manual_drive_cb(button(0.10))
            node._control_loop()
            node._publish_velocity.assert_called_with(0.0, 0.0)
            node._manual_drive_cb(button(-0.10))
            node._control_loop()
            node._publish_velocity.assert_called_with(-0.10, 0.0)

    def test_switch_discards_previous_target_and_late_observations(self):
        node = self.node
        node.person_detected = True
        node.person_distance = 1.1
        node._exercise_config_cb(SimpleNamespace(data='{"id":"pull_up","session_id":"new"}'))
        self.assertFalse(node.person_detected)
        self.assertIsNone(node.person_distance)
        node._observation_cb(SimpleNamespace(data='{"detected":true,"session_id":"old"}'))
        node.detected_pub.publish.assert_not_called()
        node._observation_cb(SimpleNamespace(data='{"detected":false,"session_id":"new"}'))
        node.detected_pub.publish.assert_called_once()

    def test_forward_lean_holds_camera_and_wheels_until_eligible_selection(self):
        node = self.node
        node._exercise_config_cb(SimpleNamespace(data='{"id":"core_reach","session_id":"lean"}'))
        node._observation_cb(SimpleNamespace(data='{"detected":true,"session_id":"lean"}'))
        node.detected_pub.publish.assert_not_called()  # No tilt adjustment from this frame.
        # The following set's "enable" can arrive before the selection itself.
        node._follow_enable_cb(SimpleNamespace(data=True))
        node._control_loop()
        self.assertFalse(node.follow_enabled)
        node._exercise_config_cb(SimpleNamespace(data='{"id":"dip","session_id":"dip"}'))
        node.last_obs_time = 0.0
        node._control_loop()
        self.assertTrue(node.follow_enabled)
        node._publish_velocity.assert_called_with(0.0, 0.0)  # Wait for fresh observations.
        node._exercise_config_cb(SimpleNamespace(data='{}'))
        self.assertFalse(node.follow_enabled)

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

    def test_start_during_wheel_discovery_then_end_and_restart_in_idle(self):
        node = self.node
        node._stop_motion()
        node.last_obs_time = 0.0
        wheels = node.get_subscriptions_info_by_topic.return_value
        node._exercise_config_cb(SimpleNamespace(data='{"id":"pull_up","session_id":"run"}'))
        node.get_subscriptions_info_by_topic.return_value = []
        with patch("time.monotonic", return_value=10.0) as clock:
            node._follow_enable_cb(SimpleNamespace(data=True))
            node._control_loop()
            self.assertFalse(node.follow_enabled)
            node.get_subscriptions_info_by_topic.return_value = wheels
            clock.return_value = 11.0
            node._control_loop()
            self.assertTrue(node.follow_enabled)
            node._exercise_config_cb(SimpleNamespace(data="{}"))
            node._follow_enable_cb(SimpleNamespace(data=False))
            node._control_loop()
            self.assertFalse(node.follow_enabled)
            node._follow_enable_cb(SimpleNamespace(data=True))
            node._control_loop()
            self.assertTrue(node.follow_enabled)
            node._publish_velocity.assert_called_with(0.0, 0.0)  # Idle still needs a fresh target.

    def test_pending_start_expires_or_is_cancelled_before_wheels_appear(self):
        node = self.node
        node._stop_motion()
        enable = SimpleNamespace(data=True)
        wheels = node.get_subscriptions_info_by_topic.return_value
        for reason in ("timeout", "pause", "manual stop", "end", "disconnect", "bridge lost", "never connected"):
            with self.subTest(reason=reason), patch("time.monotonic", return_value=20.0) as clock:
                node._exercise_config_cb(SimpleNamespace(data='{"id":"dip","session_id":"run"}'))
                node.dashboard_connected = reason != "never connected"
                node.get_subscriptions_info_by_topic.return_value = []
                node._follow_enable_cb(enable)
                if reason == "timeout":
                    clock.return_value = 31.0
                elif reason == "pause":
                    node._follow_enable_cb(SimpleNamespace(data=False))
                elif reason == "manual stop":
                    node._base_drive_cb(button(0.0))
                elif reason == "end":
                    node._exercise_config_cb(SimpleNamespace(data="{}"))
                elif reason == "disconnect":
                    node._client_count_cb(SimpleNamespace(data=0))
                elif reason == "bridge lost":
                    node.count_publishers.side_effect = lambda topic: int(topic != "/client_count")
                node._control_loop()
                node.count_publishers.side_effect = None
                node._client_count_cb(SimpleNamespace(data=1))
                node.get_subscriptions_info_by_topic.return_value = wheels
                node._control_loop()
                self.assertFalse(node.follow_enabled)
                node._publish_velocity.assert_called_with(0.0, 0.0)

    def test_only_confirmed_controller_changes_are_published(self):
        node = self.node
        node._exercise_config_cb(SimpleNamespace(data='{"id":"pull_up","session_id":"set"}'))
        node.last_obs_time = 0.0
        node._stop_motion()
        node.follow_active_pub.reset_mock()
        for how_to_stop in ("manual control", "pause", "connection loss", "wheel guard"):
            with self.subTest(how_to_stop=how_to_stop):
                node._client_count_cb(SimpleNamespace(data=1))
                node.count_publishers.side_effect = None
                node._follow_enable_cb(SimpleNamespace(data=True))
                node.follow_active_pub.publish.assert_not_called()  # Start must first pass the guard.
                node._control_loop()
                node._follow_enable_cb(SimpleNamespace(data=True))
                node._control_loop()
                self.assertEqual([m.args[0].data for m in node.follow_active_pub.publish.call_args_list], [True])
                if how_to_stop == "manual control":
                    node._base_drive_cb(button(0.05))
                elif how_to_stop == "pause":
                    node._follow_enable_cb(SimpleNamespace(data=False))
                elif how_to_stop == "connection loss":
                    node._client_count_cb(SimpleNamespace(data=0))
                else:
                    node.count_publishers.side_effect = lambda topic: 2 if topic == "/cmd_vel" else 1
                node._control_loop()
                self.assertEqual([m.args[0].data for m in node.follow_active_pub.publish.call_args_list], [True, False])
                node.follow_active_pub.reset_mock()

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
