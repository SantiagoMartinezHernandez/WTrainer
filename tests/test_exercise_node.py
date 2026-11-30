"""Drive the exercise node with camera messages and a predictable pose detector."""

import json
import unittest
from unittest.mock import Mock, patch

try:
    from rclpy.node import Node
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
        self.measure = self.enterContext(patch("exercise_app.exercises.exercise_node.measure_elbow_angles_and_draw_arms"))
        self.node = ExerciseNode()
        _, jpeg = cv2.imencode(".jpg", np.zeros((8, 12, 3), dtype=np.uint8))
        self.frame = CompressedImage(format="jpeg", data=jpeg.tobytes())

    def select(self, **fields):
        self.node.on_selection(String(data=json.dumps(fields)))

    def records(self):
        return [json.loads(call.args[0].data) for call in self.node.session.publish.call_args_list]

    def test_frame_to_gauge_and_one_complete_rep(self):
        self.select(id="pull_up", session_id="selection-1")
        self.measure.side_effect = [(160, 160), (85, 110), (155, 155),
                                    (85, 90), (None, None), (155, 155),
                                    (85, 90), (155, 170)]
        self.select(id="pull_up", session_id="selection-1")
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=range(5, 13)):
            for _ in range(7):
                self.node.on_frame(self.frame)
                self.assertEqual(self.records()[-1]["rep_count"], 0)
            self.node.on_frame(self.frame)
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertEqual(preview["angle_degrees"], 155)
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

    def test_forward_lean_measures_from_the_first_visible_frame(self):
        measure_lean = self.enterContext(patch("exercise_app.exercises.exercise_node.measure_lean_and_draw_torso"))
        measure_lean.side_effect = [None, 12, 34, 15, 7]
        self.select(id="core_reach", session_id="selection-1")
        with patch("exercise_app.exercises.exercise_node.monotonic", side_effect=[5, 6, 7, 8, 9]):
            for expected_angle in (None, 0, 22, 3):
                self.node.on_frame(self.frame)
                preview = json.loads(self.node.preview.publish.call_args.args[0].data)
                self.assertEqual(preview["angle_degrees"], expected_angle)
            self.select()
        self.assertEqual([r["rep_count"] for r in self.records()], [0, 1, 1])
        self.assertEqual(self.records()[-1]["exercise"], "core_reach")
        self.measure.assert_not_called()

        self.select(id="core_reach", session_id="selection-2")
        self.node.on_frame(self.frame)
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertEqual(preview["angle_degrees"], 0)  # Each set starts with a new baseline.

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

    def test_detector_startup_failure_finishes_set_and_explains_why_on_screen(self):
        self.detector.side_effect = RuntimeError("model unavailable")
        self.select(id="dip", session_id="selection-1")
        self.assertIsNone(self.node.current_set)
        self.assertEqual([r["status"] for r in self.records()], ["active", "finished"])
        preview = json.loads(self.node.preview.publish.call_args.args[0].data)
        self.assertIn("Pose tracking unavailable", preview["status"])
