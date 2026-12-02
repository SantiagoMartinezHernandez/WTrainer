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
                self.assertEqual(report["counting_rule"]["tracked_elbows"], "either")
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

    def test_either_elbow_can_complete_the_whole_cycle(self):
        for exercise in ("pull_up", "dip"):
            for other_arm in (None, 155):
                for side in ("left", "right"):
                    with self.subTest(exercise=exercise, side=side, other=other_arm):
                        exercise_set = ExerciseSet(exercise)
                        for angle in (150, 90, 150):
                            pair = (angle, other_arm) if side == "left" else (other_arm, angle)
                            exercise_set.count_rep_if_complete(*pair)
                        self.assertEqual(len(exercise_set.reps), 1)

    def test_two_arms_can_finish_apart_and_count_once(self):
        exercise_set = ExerciseSet("dip")
        for pair in [(160, 160), (85, 90), (155, 120), (155, 155)]:
            exercise_set.count_rep_if_complete(*pair)
        self.assertEqual(len(exercise_set.reps), 1)
        # Right stays visible throughout this next rep, including when left disappears.
        for pair in [(140, 140), (None, 90), (None, 150)]:
            exercise_set.count_rep_if_complete(*pair)
        self.assertEqual(len(exercise_set.reps), 2)

    def test_switching_visible_arms_cannot_finish_half_a_rep(self):
        exercise_set = ExerciseSet("pull_up")
        for pair in [(160, None), (90, None), (None, 160), (None, 85), (160, None)]:
            self.assertFalse(exercise_set.count_rep_if_complete(*pair))

    def test_forward_lean_counts_a_complete_cycle_on_either_visible_side(self):
        for right_side in (False, True):
            exercise_set = ExerciseSet("core_reach")
            # First seen already leaning, a shallow reach, then one full reach and return.
            angles = [60, 90, 70, 90, 65, 60, 80, 85, 90]
            pairs = [(None, a) if right_side else (a, None) for a in angles]
            completed = [exercise_set.count_rep_if_complete(*pair) for pair in pairs]
            self.assertEqual(completed, [False] * 7 + [True, False])
            report = exercise_set.to_record(finished=True)
            self.assertEqual(report["rep_count"], 1)
            self.assertEqual(report["counting_rule"], {"upright_hip_degrees": 85, "flexed_hip_degrees": 65})

    def test_forward_lean_cannot_join_two_halves_after_tracking_loss_or_double_count(self):
        exercise_set = ExerciseSet("core_reach")
        for pair in [(90, None), (60, None), (None, 90), (None, 60), (90, None)]:
            self.assertFalse(exercise_set.count_rep_if_complete(*pair))
        for pair in [(90, 90), (60, 60), (88, 80), (90, 90)]:
            exercise_set.count_rep_if_complete(*pair)
        self.assertEqual(len(exercise_set.reps), 1)
