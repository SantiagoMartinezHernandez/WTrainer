"""Exercise camera geometry can be tested without a Pi, camera or pose model."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from exercise_app.exercises.arm_tracking import detect_person, measure_elbow_angles_and_draw_arms
from exercise_app.exercises.elbow_angle import elbow_angle_degrees


class ArmTrackingTests(unittest.TestCase):
    def test_both_elbows_measured_from_one_camera_frame(self):
        # The left elbow makes a right angle on the wide frame and the right arm is straight.
        person = [SimpleNamespace(x=0, y=0, visibility=0) for _ in range(33)]
        person[11] = SimpleNamespace(x=0.375, y=0.25, visibility=1)
        person[13] = SimpleNamespace(x=0.5, y=0.5, visibility=1)
        person[15] = SimpleNamespace(x=0.625, y=0.25, visibility=1)
        person[12] = SimpleNamespace(x=0.75, y=0.25, visibility=1)
        person[14] = SimpleNamespace(x=0.75, y=0.5, visibility=1)
        person[16] = SimpleNamespace(x=0.75, y=0.75, visibility=1)
        detector = Mock()
        detector.detect_for_video.return_value.pose_landmarks = [person]
        frame = SimpleNamespace(shape=(320, 640, 3))
        with patch.dict("sys.modules", {"cv2": Mock(), "mediapipe": Mock()}):
            landmarks = detect_person(frame, detector, 123)
            left, right = measure_elbow_angles_and_draw_arms(frame, landmarks)
            self.assertAlmostEqual(left, 90)
            self.assertAlmostEqual(right, 180)
            detector.detect_for_video.assert_called_once()
            self.assertEqual(detector.detect_for_video.call_args.args[1], 123)
            person[13].visibility = 0.5
            self.assertEqual(measure_elbow_angles_and_draw_arms(frame, landmarks), (None, 180))
            person[16].x = 1.2  # The right wrist is outside the image.
            self.assertEqual(measure_elbow_angles_and_draw_arms(frame, landmarks), (None, None))
            person[13].visibility = 1
            left, right = measure_elbow_angles_and_draw_arms(frame, landmarks)
            self.assertAlmostEqual(left, 90)
            self.assertIsNone(right)

    def test_overlapping_joints_have_no_angle(self):
        self.assertIsNone(elbow_angle_degrees((0, 0), (0, 0), (2, 1)))
