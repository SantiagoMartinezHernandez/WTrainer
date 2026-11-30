"""Exercise camera geometry can be tested without a Pi, camera or pose model."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from exercise_app.exercises.arm_tracking import find_visible_left_arm
from exercise_app.exercises.elbow_angle import elbow_angle_degrees


class ArmTrackingTests(unittest.TestCase):
    def test_right_angle_on_a_wide_frame_with_only_the_left_arm_visible(self):
        # These stand-in landmarks form a right angle after scaling x and y to pixels.
        person = [SimpleNamespace(x=0, y=0, visibility=0) for _ in range(33)]
        person[11] = SimpleNamespace(x=0.375, y=0.25, visibility=1)
        person[13] = SimpleNamespace(x=0.5, y=0.5, visibility=1)
        person[15] = SimpleNamespace(x=0.625, y=0.25, visibility=1)
        detector = Mock()
        detector.detect.return_value.pose_landmarks = [person]
        frame = SimpleNamespace(shape=(320, 640, 3))
        with patch.dict("sys.modules", {"cv2": Mock(), "mediapipe": Mock()}):
            points = find_visible_left_arm(frame, detector)
            self.assertAlmostEqual(elbow_angle_degrees(*points), 90)
            person[13].visibility = 0.5
            self.assertIsNone(find_visible_left_arm(frame, detector))

    def test_overlapping_joints_have_no_angle(self):
        self.assertIsNone(elbow_angle_degrees((0, 0), (0, 0), (2, 1)))
