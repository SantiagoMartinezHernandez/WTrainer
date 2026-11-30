import unittest
from unittest.mock import patch

from exercise_app.exercises.exercise_set import ExerciseSet


class ExerciseSetTests(unittest.TestCase):
    def test_count_complete_cycles_and_record_the_gap(self):
        for exercise in ("pull_up", "dip"):
            with self.subTest(exercise=exercise), patch("exercise_app.exercises.exercise_set.monotonic") as clock:
                # Supply the time of each camera reading so the report has predictable timings.
                clock.return_value = 0
                exercise_set = ExerciseSet(exercise)
                for second, angle in [(1, 150), (2, 140), (3, 90), (4, 150),
                                      (6, 155), (7, 130), (8, 85), (9, 155)]:
                    clock.return_value = second
                    exercise_set.count_rep_if_complete(angle, angle)
                clock.return_value = 12
                report = exercise_set.to_record(finished=True)
                self.assertEqual((report["rep_count"], report["elapsed_seconds"]), (2, 12))
                self.assertTrue(report["counting_rule"]["both_elbows_required"])
                self.assertIsNone(report["reps"][0]["interval_seconds"])
                # Rep 1 ended at 4 s. Rep 2 moved from 7 to 9 s after a 3 s pause.
                self.assertEqual(report["reps"][1], {
                    "number": 2, "elapsed_seconds": 9, "duration_seconds": 2,
                    "interval_seconds": 5, "pause_seconds": 3,
                })

    def test_partial_reps_holds_and_lost_tracking(self):
        exercise_set = ExerciseSet("dip")
        for angle in [80, 90, 151, 130, 151, 89, None, 155, 155]:
            self.assertFalse(exercise_set.count_rep_if_complete(angle, angle))
        for angle in [90, 89, 90, 120, 149]:
            self.assertFalse(exercise_set.count_rep_if_complete(angle, angle))
        self.assertTrue(exercise_set.count_rep_if_complete(150, 150))
        self.assertFalse(exercise_set.count_rep_if_complete(155, 155))
        self.assertEqual(len(exercise_set.reps), 1)

    def test_both_elbows_must_reach_each_posture(self):
        for exercise in ("pull_up", "dip"):
            with self.subTest(exercise=exercise):
                exercise_set = ExerciseSet(exercise)
                for left, right in [
                    (165, 145), (85, 85), (150, 150),  # Only one arm was straight at the start.
                    (75, 100), (100, 75), (150, 150),  # Neither frame has both arms bent.
                    (90, 90), (165, 145), (145, 165),  # Each arm straightens separately.
                ]:
                    self.assertFalse(exercise_set.count_rep_if_complete(left, right))
                self.assertTrue(exercise_set.count_rep_if_complete(150, 150))
                self.assertEqual(len(exercise_set.reps), 1)

    def test_forward_lean_requires_target_and_return_after_tracking_loss(self):
        exercise_set = ExerciseSet("core_reach")
        for angle in (0, -25, 0, 19, 0, 22, None, 24, 0, 22, 24, 6):
            self.assertFalse(exercise_set.count_rep_if_complete(angle))
        self.assertTrue(exercise_set.count_rep_if_complete(5))
        self.assertFalse(exercise_set.count_rep_if_complete(2))
        report = exercise_set.to_record(finished=True)
        self.assertEqual(report["rep_count"], 1)
        self.assertEqual(report["counting_rule"], {"lean_degrees": 20, "return_degrees": 5})
