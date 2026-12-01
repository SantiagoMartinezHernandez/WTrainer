"""Drive the exercise node with camera messages and a predictable pose detector."""

import base64
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

try:
    from rclpy.node import Node
    from rclpy.qos import QoSCompatibility, QoSProfile, ReliabilityPolicy, qos_check_compatible
    from std_msgs.msg import String
    from sensor_msgs.msg import CompressedImage
    import cv2
    import numpy as np
    from exercise_app.exercises.exercise_node import ExerciseNode
except ModuleNotFoundError as error:
    if error.name != "rclpy":
        raise
    ExerciseNode = None


@unittest.skipUnless(ExerciseNode, "source ROS Jazzy to run the camera callbacks")
class ExerciseNodeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(Node, "__init__", return_value=None))
        self.enterContext(patch.multiple(Node, create_publisher=lambda *args: Mock(),
                                         create_subscription=Mock(), get_logger=Mock()))
        self.detector = self.enterContext(patch("exercise_app.exercises.exercise_node.create_pose_detector"))
        self.enterContext(patch.dict("sys.modules", {"mediapipe": Mock()}))
        self.detector.return_value.detect_for_video.return_value.pose_landmarks = []
        self.measure = self.enterContext(patch("exercise_app.exercises.exercise_node.measure_elbow_angles_and_draw_arms"))
        self.node = ExerciseNode()
        _, jpeg = cv2.imencode(".jpg", np.zeros((8, 12, 3), dtype=np.uint8))
        self.frame = CompressedImage(format="jpeg", data=jpeg.tobytes())

    def select(self, **fields):
        self.node.on_selection(String(data=json.dumps(fields)))

    def records(self):
        return [json.loads(call.args[0].data) for call in self.node.session.publish.call_args_list]

    def test_camera_accepts_both_sensor_reliability_profiles(self):
        camera_qos = next(call.args[-1] for call in self.node.create_subscription.call_args_list
                          if call.args[1] == "/image_raw/compressed")
        self.assertEqual(camera_qos.depth, 1)
        for reliability in (ReliabilityPolicy.RELIABLE, ReliabilityPolicy.BEST_EFFORT):
            offered = QoSProfile(depth=1, reliability=reliability)
            compatibility, _ = qos_check_compatible(offered, camera_qos)
            self.assertNotEqual(compatibility, QoSCompatibility.ERROR)

    def test_tracking_error_preserves_camera_and_recovers_next_frame(self):
        self.select(id="pull_up", session_id="tracking-test")
        self.measure.side_effect = [(160, None), (85, None), (None, None), (160, None)]
        detect = self.detector.return_value.detect_for_video
        no_pose = SimpleNamespace(pose_landmarks=[])
        detect.side_effect = [no_pose, no_pose, RuntimeError("inference failed"), no_pose]
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=[5, 6, 7, 8]):
            for _ in range(3):
                self.node.on_frame(self.frame)
            preview = json.loads(self.node.preview.publish.call_args.args[0].data)
            self.assertIn("Pose tracking failed", preview["status"])
            self.assertIsNone(preview["angle_degrees"])
            jpeg = np.frombuffer(base64.b64decode(preview["image"]), dtype=np.uint8)
            self.assertEqual(cv2.imdecode(jpeg, cv2.IMREAD_COLOR).shape[:2], (8, 12))
            observation = json.loads(self.node.framing.publish.call_args.args[0].data)
            self.assertFalse(observation["detected"])
            self.node.on_frame(self.frame)
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertEqual(preview["angle_degrees"], 160)
        self.assertEqual(self.node.current_set.reps, [])  # No rep across a missing measurement.

    def test_frame_to_gauge_and_one_complete_rep(self):
        self.select(id="pull_up", session_id="selection-1")
        self.measure.side_effect = [(160, None), (85, None), (None, 155),
                                    (None, 90), (None, None), (None, 155),
                                    (None, 90), (None, 170)]
        self.select(id="pull_up", session_id="selection-1")
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=range(5, 13)):
            for _ in range(7):
                self.node.on_frame(self.frame)
                self.assertEqual(self.records()[-1]["rep_count"], 0)
            self.node.on_frame(self.frame)
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertEqual(preview["angle_degrees"], 170)
        self.assertEqual(preview["session_id"], self.records()[0]["session_id"])
        self.assertIn("Right elbow: 170", preview["status"])
        self.assertTrue(preview["image"])
        self.select()
        self.select()  # Repeated Stop must not save another report.
        self.assertEqual([r["rep_count"] for r in self.records()], [0, 1, 1])
        self.assertEqual([r["status"] for r in self.records()], ["active", "active", "finished"])
        self.assertIsNone(self.records()[0]["ended_at"])
        self.assertTrue(self.records()[-1]["ended_at"])
        self.assertEqual(len({r["session_id"] for r in self.records()}), 1)
        self.detector.assert_called_once()
        self.detector.return_value.close.assert_called_once()

    def test_bar_framing_shares_one_detection_with_arm_measurement(self):
        shoulders = [SimpleNamespace(x=0.2, y=0.3, visibility=0.60) for _ in range(33)]
        shoulders[12].x, shoulders[12].y = 0.55555, 0.7
        detect = self.detector.return_value.detect_for_video
        detect.return_value.pose_landmarks = [shoulders]
        self.measure.return_value = (120, None)
        self.select(id="dip", session_id="set-1")
        self.node.on_frame(self.frame)
        detect.assert_called_once()
        self.assertIs(self.measure.call_args.args[1], shoulders)
        observation = json.loads(self.node.framing.publish.call_args.args[0].data)
        self.assertEqual(observation, {"session_id": "set-1", "detected": True,
                                       "mid_x": 0.3778, "mid_y": 0.5, "shoulder_width": 0.3555})
        shoulders[12].visibility = 0.59
        self.node.on_frame(self.frame)
        self.assertEqual(json.loads(self.node.framing.publish.call_args.args[0].data),
                         {"session_id": "set-1", "detected": False})
        self.select(id="pull_up", session_id="set-2")
        detect.return_value.pose_landmarks = []
        self.node.on_frame(self.frame)
        self.assertEqual(json.loads(self.node.framing.publish.call_args.args[0].data),
                         {"session_id": "set-2", "detected": False})
        self.assertEqual(detect.call_count, 3)
        self.assertEqual(self.node.framing.publish.call_count, 3)
        self.select()
        self.node.on_frame(self.frame)
        self.assertEqual(self.node.framing.publish.call_count, 3)

    def test_camera_scores_every_frame_and_publishes_ten_previews_per_second(self):
        self.select(id="dip", session_id="preview-test")
        self.node.preview.publish.reset_mock()
        self.measure.return_value = (90, None)
        # A 15 fps input. Two callbacks can land in the same millisecond after a delay.
        frame_times = [3 + i / 15 for i in range(15)] + [3 + 14 / 15]
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=frame_times):
            for _ in frame_times:
                self.node.on_frame(self.frame)
        timestamps = [call.args[1] for call in self.detector.return_value.detect_for_video.call_args_list]
        self.assertEqual(len(timestamps), len(frame_times))
        self.assertTrue(all(a < b for a, b in zip(timestamps, timestamps[1:])))
        self.assertEqual(self.measure.call_count, len(frame_times))
        self.assertEqual(self.node.preview.publish.call_count, 10)

    def test_core_reach_displays_the_actual_hip_angle_and_scores_a_full_cycle(self):
        self.select(id="core_reach", session_id="selection-1")
        _, jpeg = cv2.imencode(".jpg", np.zeros((240, 320, 3), dtype=np.uint8))
        frame = CompressedImage(format="jpeg", data=jpeg.tobytes())
        person = [SimpleNamespace(x=0, y=0, visibility=0) for _ in range(33)]
        person[24] = SimpleNamespace(x=0.5, y=0.5, visibility=1)   # Right hip
        person[26] = SimpleNamespace(x=0.75, y=0.5, visibility=1)  # Right knee
        self.detector.return_value.detect_for_video.return_value.pose_landmarks = [person]

        # Selecting while leaned forward still shows 45°. The first return only arms the counter.
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=[5, 6, 7, 8]):
            for shoulder_x, expected_angle, reps in ((0.6875, 45, 0), (0.5, 90, 0),
                                                    (0.6875, 45, 0), (0.5, 90, 1)):
                person[12] = SimpleNamespace(x=shoulder_x, y=0.25, visibility=1)
                self.node.on_frame(frame)
                preview = json.loads(self.node.preview.publish.call_args.args[0].data)
                self.assertAlmostEqual(preview["angle_degrees"], expected_angle)
                self.assertIn(f"Right hip: {expected_angle}°", preview["status"])
                self.assertTrue(preview["image"])
                self.assertEqual(self.records()[-1]["rep_count"], reps)
            self.select()
        self.assertEqual([r["rep_count"] for r in self.records()], [0, 1, 1])
        self.assertEqual(self.records()[-1]["exercise"], "core_reach")
        self.measure.assert_not_called()
        self.node.framing.publish.assert_not_called()

    def test_switch_to_guided_or_stop_coach(self):
        self.select(id="dip", session_id="selection-1")
        self.select(id="left_elbow_flexion", session_id="selection-2")
        self.node.on_frame(self.frame)
        self.measure.assert_not_called()
        self.assertEqual(self.records()[-1]["status"], "finished")
        self.select(id="dip", session_id="selection-3")
        self.select(end_reason="shutdown")  # The coach can send extra details. Only the choice matters.
        self.assertEqual([r["status"] for r in self.records()], ["active", "finished", "active", "finished"])

    def test_new_selection_finishes_previous_set_before_starting_next(self):
        self.select(id="dip", session_id="selection-1")
        self.select(id="dip", session_id="selection-2")  # Same exercise, new set.
        self.select(id="pull_up", session_id="selection-3")
        self.assertEqual([(r["exercise"], r["status"]) for r in self.records()], [
            ("dip", "active"), ("dip", "finished"), ("dip", "active"),
            ("dip", "finished"), ("pull_up", "active"),
        ])
        ids = [r["session_id"] for r in self.records()]
        self.assertEqual((ids[0], ids[2]), (ids[1], ids[3]))
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual([r["set_number"] for r in self.records()], [1, 1, 2, 2, 3])
        self.assertEqual({r["node_run_id"] for r in self.records()}, {self.node.node_run_id})

    def test_detector_startup_failure_still_shows_camera_and_can_retry(self):
        self.detector.side_effect = RuntimeError("model unavailable")
        self.select(id="dip", session_id="selection-1")
        self.measure.return_value = (None, None)
        self.node.on_frame(self.frame)
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertTrue(preview["image"])
        self.assertIsNone(preview["angle_degrees"])
        self.assertEqual(preview["session_id"], self.node.current_set.session_id)
        self.assertIn("Pose tracking unavailable", preview["status"])
        self.detector.return_value.detect_for_video.assert_not_called()
        self.select()
        self.assertEqual([r["status"] for r in self.records()], ["active", "finished"])
        self.detector.side_effect = None
        self.select(id="dip", session_id="selection-2")
        self.node.on_frame(self.frame)
        self.detector.return_value.detect_for_video.assert_called_once()
