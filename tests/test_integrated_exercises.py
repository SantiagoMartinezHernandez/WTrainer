"""Exercise the coach callbacks with recorded messages. No camera, ROS network or motors."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from trainerbot_rehab.laptop.voice_commands import command_from_words

try:
    from rclpy.node import Node
    from std_msgs.msg import String
    from trainerbot_rehab.laptop.rehab_coach_node import RehabCoachNode
except ModuleNotFoundError as error:
    if error.name != "rclpy":
        raise
    RehabCoachNode = None


class ExerciseInputsTests(unittest.TestCase):
    def test_spoken_exercise_names_map_to_dashboard_ids(self):
        for phrase, exercise in (
            ("start pull ups", "pull_up"), ("begin dips", "dip"), ("right elbow", "right_elbow_flexion"),
            ("left elbow", "left_elbow_flexion"), ("shoulder raise", "shoulder_abduction"),
            ("core reach", "seated_core_lean"), ("finish set", "stop"),
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(command_from_words(phrase.split()), exercise)


@unittest.skipUnless(RehabCoachNode, "source ROS Jazzy to run the coach callback tests")
class CoachTests(unittest.TestCase):
    def setUp(self):
        # Capture publications from the real coach callbacks without starting ROS.
        def publisher(*args):
            return Mock()

        self.clock = self.enterContext(patch("trainerbot_rehab.laptop.rehab_coach_node.time.monotonic", return_value=0))
        self.enterContext(patch.object(Node, "__init__", return_value=None))
        self.enterContext(patch.multiple(Node, create_publisher=publisher, create_subscription=Mock(),
                                         create_timer=Mock(), get_logger=Mock()))
        catalog = Path(__file__).resolve().parents[1] / "config" / "exercise_catalog.json"
        exercises = json.loads(catalog.read_text(encoding="utf-8"))["exercises"]
        self.enterContext(patch("trainerbot_rehab.laptop.rehab_coach_node._load_catalog",
                                return_value={ex["id"]: ex for ex in exercises}))
        self.node = RehabCoachNode()

    def frame(self, angle, session_id=None):
        self.clock.return_value += 1
        summary = {"session_id": session_id or self.node.active_session_id, "detected": angle is not None,
                   "focus_visible": angle is not None, "focus_angle_deg": angle}
        self.node._on_landmarks(String(data=json.dumps(summary)))

    def test_bar_exercise_routes_voice_and_buttons_to_same_session_and_follower(self):
        self.node._on_voice_command(String(data="pull_up"))
        selected = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertEqual(selected["id"], "pull_up")
        self.assertEqual(selected["framing_distance_m"], self.node.catalog["left_elbow_flexion"]["framing_distance_m"])
        self.assertFalse(selected["stationary"])
        self.assertTrue(self.node.follow_pub.publish.call_args.args[0].data)
        self.assertTrue(selected["session_id"])
        self.node._on_selected_game(String(data="pull_up"))
        self.assertEqual(self.node.active_session_id, selected["session_id"])

        self.node._on_selected_game(String(data="stop_follower"))
        self.assertFalse(self.node.follow_pub.publish.call_args.args[0].data)
        self.node._on_voice_command(String(data="start"))
        self.node._on_selected_game(String(data="start_follower"))
        self.assertTrue(self.node.follow_pub.publish.call_args.args[0].data)
        for angle in (155, 85, 155):
            self.frame(angle)
        self.assertEqual(self.node.rep_count, 0)  # Only Assaf's node counts bar exercises.

        self.node._on_selected_game(String(data="dip"))
        dip = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertEqual(dip["framing_distance_m"], selected["framing_distance_m"])
        self.assertNotEqual(self.node.active_session_id, selected["session_id"])
        self.node._on_voice_command(String(data="stop"))
        self.assertEqual(self.node.active_ex_pub.publish.call_args.args[0].data, "{}")
        self.assertFalse(self.node.follow_pub.publish.call_args.args[0].data)

    def test_guided_target_and_custom_exercises_use_santis_score(self):
        # Guided exercises have their own score, with no pull-up or dip report.
        for entry in self.node.catalog.values():
            if "target_angle_min" not in entry:
                continue
            with self.subTest(exercise=entry["id"]):
                self.node._on_selected_game(String(data=entry.get("legacy_alias", entry["id"])))
                self.assertEqual(self.node.active_exercise["id"], entry["id"])
                selected = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
                self.assertIs(selected["stationary"], False)
                for _ in range(entry["target_reps"]):
                    for angle in [entry["target_angle_min"]] * 5 + [entry["rest_angle"]] * 5:
                        if self.node.active_exercise:
                            self.frame(angle)
                self.assertIsNone(self.node.active_exercise)
                self.assertEqual(self.node.rep_count, entry["target_reps"])
                self.assertEqual(self.node.rep_status_pub.publish.call_args.args[0].data,
                                 f"{entry['target_reps']} / {entry['target_reps']} reps")
        self.node._on_load_exercise(String(data=json.dumps({"name": "Custom raise", "focus_joints": [23, 11, 13]})))
        self.assertEqual(self.node.active_exercise["name"], "Custom raise")
        self.node._stop_exercise("Stopped.")

    def test_forward_lean_routes_to_exercise_app_and_disables_follow(self):
        self.node._on_selected_game(String(data="core_reach"))
        selected = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertEqual(selected["id"], "core_reach")
        self.assertEqual(selected["name"], "Seated Forward Lean")
        self.assertEqual(selected["focus_joints"], [11, 23, 25])
        self.assertTrue(selected["stationary"])
        self.assertFalse(self.node.follow_pub.publish.call_args.args[0].data)
        self.node._on_selected_game(String(data="start_follower"))
        self.assertFalse(self.node.follow_pub.publish.call_args.args[0].data)

        self.node._on_selected_game(String(data="seated_core_lean"))
        guided = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertEqual(guided["id"], "seated_core_lean")
        self.assertFalse(guided["stationary"])

    def test_switch_from_page_one_to_guided_ignores_old_frames(self):
        self.node._on_selected_game(String(data="pull_up"))
        first_id = self.node.active_session_id
        self.node._on_selected_game(String(data="left_elbow_flexion"))
        selected = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertFalse(selected["stationary"])
        self.assertNotEqual(selected["session_id"], first_id)
        for angle in (155, 85, 155):
            self.frame(angle, first_id)
        self.assertEqual(self.node.rep_count, 0)

    def test_coach_shutdown_closes_the_external_set(self):
        self.node._on_selected_game(String(data="dip"))
        self.node._finish_session("shutdown")
        ended = json.loads(self.node.active_ex_pub.publish.call_args.args[0].data)
        self.assertEqual(ended, {"end_reason": "shutdown"})
        self.assertIsNone(self.node.active_session_id)

    def test_holding_core_target_does_not_award_a_rep(self):
        self.node._on_selected_game(String(data="seated_core_lean"))
        for _ in range(12):
            self.frame(102)
        self.assertEqual(self.node.rep_count, 0)
        for _ in range(5):
            self.frame(90)
        self.assertEqual(self.node.rep_count, 1)
