"""Check the side-view hip geometry and the green lines shown on the gauge side."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from exercise_app.exercises.forward_lean_angle import measure_hip_angles_and_draw_torso


class ForwardLeanTests(unittest.TestCase):
    def setUp(self):
        self.frame = SimpleNamespace(shape=(320, 640, 3))
        self.person = [SimpleNamespace(x=0, y=0, visibility=0) for _ in range(33)]
        self.cv2 = Mock()
        self.enterContext(patch.dict("sys.modules", {"cv2": self.cv2}))

    def set_joint(self, index, x, y):
        self.person[index] = SimpleNamespace(x=x / 640, y=y / 320, visibility=1)

    def test_left_and_right_angles_use_the_middle_joint_and_the_picture_shape(self):
        self.set_joint(23, 240, 160)  # Left hip
        self.set_joint(25, 400, 160)
        self.set_joint(11, 320, 80)   # Leaned toward the left knee
        self.set_joint(24, 288, 192)  # Right hip
        self.set_joint(26, 448, 192)
        self.set_joint(12, 288, 96)   # Upright on the right
        left, right = measure_hip_angles_and_draw_torso(self.frame, self.person)
        self.assertAlmostEqual(left, 45)
        self.assertAlmostEqual(right, 90)
        self.assertEqual(self.cv2.line.call_args_list, [
            call(self.frame, (240, 160), (320, 80), (0, 255, 0), 3),
            call(self.frame, (240, 160), (400, 160), (0, 255, 0), 3),
        ])

    def test_mirrored_right_profile_occlusion_and_overlapping_joints(self):
        self.set_joint(24, 320, 160)
        self.set_joint(26, 160, 160)
        self.set_joint(12, 240, 80)
        left, right = measure_hip_angles_and_draw_torso(self.frame, self.person)
        self.assertIsNone(left)
        self.assertAlmostEqual(right, 45)
        self.assertEqual(self.cv2.line.call_args_list[-1],
                         call(self.frame, (320, 160), (160, 160), (0, 255, 0), 3))
        self.set_joint(12, 400, 80)  # Leaning away from the knees opens the angle.
        self.assertAlmostEqual(measure_hip_angles_and_draw_torso(self.frame, self.person)[1], 135)
        self.set_joint(26, 320, 160)
        self.assertEqual(measure_hip_angles_and_draw_torso(self.frame, self.person), (None, None))
        self.set_joint(26, 160, 160)
        self.person[26].visibility = 0
        self.assertEqual(measure_hip_angles_and_draw_torso(self.frame, self.person), (None, None))
