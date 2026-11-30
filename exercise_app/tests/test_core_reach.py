"""Check the forward-lean geometry without a camera or pose model."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from exercise_app.exercises.forward_lean_angle import forward_lean_degrees, measure_lean_and_draw_torso


class ForwardLeanTests(unittest.TestCase):
    def test_forward_is_positive_when_facing_either_direction(self):
        hip = (100, 200)
        self.assertEqual(forward_lean_degrees((100, 100), hip, (150, 220)), 0)
        self.assertEqual(forward_lean_degrees((200, 100), hip, (150, 220)), 45)
        self.assertEqual(forward_lean_degrees((0, 100), hip, (50, 220)), 45)
        self.assertEqual(forward_lean_degrees((0, 100), hip, (150, 220)), -45)
        self.assertIsNone(forward_lean_degrees(hip, hip, (150, 220)))
        self.assertIsNone(forward_lean_degrees((200, 100), hip, (100, 220)))

    def test_uses_side_view_pixels_and_skips_a_hidden_hip(self):
        person = [SimpleNamespace(x=0, y=0, visibility=0) for _ in range(33)]
        person[11] = SimpleNamespace(x=0.5, y=0.25, visibility=1)
        person[23] = SimpleNamespace(x=0.375, y=0.5, visibility=1)
        person[25] = SimpleNamespace(x=0.625, y=0.5, visibility=1)
        detector = Mock()
        detector.detect.return_value.pose_landmarks = [person]
        frame = SimpleNamespace(shape=(320, 640, 3))
        cv2 = Mock()
        with patch.dict("sys.modules", {"cv2": cv2, "mediapipe": Mock()}):
            self.assertEqual(measure_lean_and_draw_torso(frame, detector), 45)
            cv2.line.assert_called_once_with(frame, (240, 160), (320, 80), (0, 255, 0), 3)
            person[23].visibility = 0.5
            self.assertIsNone(measure_lean_and_draw_torso(frame, detector))
