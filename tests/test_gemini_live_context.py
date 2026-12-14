"""Tests for Gemini Live camera-frame + workout telemetry parallel streaming."""

import asyncio
import base64
import json
import sys
import types as py_types
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


def _import_ros_modules_with_optional_stubs():
    """Import gemini_live_node and speaker_node cleanly even on non-ROS machines."""
    try:
        import rclpy  # noqa: F401
        from std_msgs.msg import Bool, String, UInt8MultiArray  # noqa: F401
        from rclpy.node import Node as _RosNode
        from std_msgs.msg import Bool as _RosBool
        from std_msgs.msg import String as _RosString
        from std_msgs.msg import UInt8MultiArray as _RosUInt8
        from trainerbot_rehab.laptop import gemini_live_node as _gl_mod
        from trainerbot_rehab.robot import speaker_node as _sp_mod
        return _RosNode, _RosBool, _RosString, _RosUInt8, _gl_mod, _sp_mod
    except ModuleNotFoundError:
        pass

    rclpy_mod = py_types.ModuleType("rclpy")
    rclpy_mod.ok = lambda: False

    node_mod = py_types.ModuleType("rclpy.node")

    class _StubNode:
        def __init__(self, *args, **kwargs):
            pass

        def get_logger(self):
            return Mock()

    node_mod.Node = _StubNode

    qos_mod = py_types.ModuleType("rclpy.qos")

    class _StubEnum:
        KEEP_LAST = 1
        RELIABLE = 1
        VOLATILE = 1
        TRANSIENT_LOCAL = 1

    class _StubQoSProfile:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    qos_mod.DurabilityPolicy = _StubEnum
    qos_mod.HistoryPolicy = _StubEnum
    qos_mod.ReliabilityPolicy = _StubEnum
    qos_mod.QoSProfile = _StubQoSProfile

    std_msgs_mod = py_types.ModuleType("std_msgs")
    std_msg_mod = py_types.ModuleType("std_msgs.msg")

    class _Msg:
        def __init__(self, data=None):
            self.data = data

    std_msg_mod.Bool = _Msg
    std_msg_mod.String = _Msg
    std_msg_mod.UInt8MultiArray = _Msg
    std_msgs_mod.msg = std_msg_mod

    stubs = {
        "rclpy": rclpy_mod,
        "rclpy.node": node_mod,
        "rclpy.qos": qos_mod,
        "std_msgs": std_msgs_mod,
        "std_msgs.msg": std_msg_mod,
    }
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        from trainerbot_rehab.laptop import gemini_live_node as _gl_mod
        from trainerbot_rehab.robot import speaker_node as _sp_mod
        return _StubNode, _Msg, _Msg, _Msg, _gl_mod, _sp_mod
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


Node, Bool, String, UInt8MultiArray, gemini_live_node, speaker_node = _import_ros_modules_with_optional_stubs()
GeminiLiveNode = gemini_live_node.GeminiLiveNode
SpeakerNode = speaker_node.SpeakerNode
build_live_workout_context = gemini_live_node.build_live_workout_context

try:
    import cv2  # noqa: F401
    import numpy as np
    from trainerbot_rehab.common.auto_luminosity import AutoLuminosity
    HAS_CV2 = True
except ModuleNotFoundError:
    HAS_CV2 = False
    np = None
    AutoLuminosity = None


class BuildLiveWorkoutContextTests(unittest.TestCase):
    def test_empty_inputs_return_none(self):
        snapshot, key = build_live_workout_context(
            active_exercise=None,
            preview_meta=None,
            preview_age_s=None,
            session=None,
            rep_status="",
            coach_warning="",
            telemetry=None,
            telemetry_age_s=None,
        )
        self.assertIsNone(snapshot)
        self.assertEqual(key, ())

    def test_page_one_active_session_and_priority_key(self):
        session = {
            "session_id": "s1",
            "exercise": "pull_up",
            "exercise_name": "Pull-ups",
            "status": "active",
            "rep_count": 3,
            "elapsed_seconds": 14.2,
            "counting_rule": {"extended_degrees": 150, "bent_degrees": 90},
            "reps": [
                {"number": 1, "duration_seconds": 2.0, "pause_seconds": None, "interval_seconds": None},
                {"number": 2, "duration_seconds": 2.4, "pause_seconds": 1.1, "interval_seconds": 3.5},
                {"number": 3, "duration_seconds": 2.5, "pause_seconds": 1.3, "interval_seconds": 3.8},
            ],
        }
        snapshot_json, key1 = build_live_workout_context(
            active_exercise={"id": "pull_up", "name": "Pull-ups"},
            preview_meta={"source": "exercise", "status": "Left elbow: 88 deg", "angle_deg": 88.2},
            preview_age_s=0.5,
            session=session,
            rep_status="No guided exercise in progress",
            coach_warning="Ready",
            telemetry=None,
            telemetry_age_s=None,
        )
        self.assertIsNotNone(snapshot_json)
        data = json.loads(snapshot_json)
        self.assertEqual(data["active_exercise"], {"id": "pull_up", "name": "Pull-ups"})
        self.assertEqual(data["camera_preview"]["angle_deg"], 88.2)
        self.assertEqual(data["exercise_set"]["rep_count"], 3)
        self.assertEqual(data["exercise_set"]["avg_rep_duration_s"], 2.3)
        self.assertEqual(data["exercise_set"]["last_rep"]["number"], 3)
        self.assertNotIn("guided_rep_status", data)

        session_next = dict(session, rep_count=4)
        _, key2 = build_live_workout_context(
            active_exercise={"id": "pull_up", "name": "Pull-ups"},
            preview_meta=None,
            preview_age_s=None,
            session=session_next,
            rep_status="",
            coach_warning="Ready",
            telemetry=None,
            telemetry_age_s=None,
        )
        self.assertNotEqual(key1, key2)

    def test_page_one_finished_session_remains_available(self):
        session = {
            "exercise": "dip",
            "exercise_name": "Dips",
            "status": "finished",
            "rep_count": 5,
            "elapsed_seconds": 22.0,
            "reps": [{"number": 5, "duration_seconds": 1.9, "pause_seconds": 0.8}],
        }
        snapshot_json, _ = build_live_workout_context(
            active_exercise=None,
            preview_meta=None,
            preview_age_s=None,
            session=session,
            rep_status="",
            coach_warning="",
            telemetry=None,
            telemetry_age_s=None,
        )
        data = json.loads(snapshot_json)
        self.assertEqual(data["active_exercise"], "Idle")
        self.assertEqual(data["exercise_set"]["status"], "finished")
        self.assertEqual(data["exercise_set"]["rep_count"], 5)

    def test_guided_landmarks_hallmarks_and_stale_filtering(self):
        landmarks = {
            "detected": True,
            "focus_angle_deg": 62.4,
            "left_elbow_deg": 62.4,
            "right_elbow_deg": None,
            "left_elbow_flare_deg": 18.2,
            "right_elbow_flare_deg": None,
            "shoulder_shrug_ratio": 0.08,
            "torso_tilt_deg": 3.5,
            "spine_lean_deg": None,
            "distance_m": 1.38,
        }
        fresh_json, _ = build_live_workout_context(
            active_exercise={"id": "left_elbow_flexion", "name": "Left Elbow Flexion"},
            preview_meta=None,
            preview_age_s=None,
            session=None,
            rep_status="2 / 5 reps",
            coach_warning="Keep your elbow tucked close to your side.",
            telemetry=landmarks,
            telemetry_age_s=1.2,
        )
        fresh = json.loads(fresh_json)
        self.assertEqual(fresh["guided_rep_status"], "2 / 5 reps")
        self.assertIn("elbow tucked", fresh["posture_warning"])
        self.assertEqual(fresh["landmarks"]["left_elbow_flare_deg"], 18.2)
        self.assertEqual(fresh["landmarks"]["distance_m"], 1.38)
        self.assertNotIn("right_elbow_deg", fresh["landmarks"])
        self.assertNotIn("spine_lean_deg", fresh["landmarks"])

        stale_json, _ = build_live_workout_context(
            active_exercise={"id": "left_elbow_flexion", "name": "Left Elbow Flexion"},
            preview_meta=None,
            preview_age_s=None,
            session=None,
            rep_status="2 / 5 reps",
            coach_warning="",
            telemetry=landmarks,
            telemetry_age_s=7.5,
        )
        stale = json.loads(stale_json)
        self.assertNotIn("landmarks", stale)

    def test_rep_duration_stats_and_hallmark_window(self):
        session = {
            "exercise": "dip",
            "exercise_name": "Dips",
            "status": "active",
            "rep_count": 2,
            "elapsed_seconds": 10.0,
            "reps": [
                {"number": 1, "duration_seconds": 1.6, "pause_seconds": None},
                {"number": 2, "duration_seconds": 2.4, "pause_seconds": 1.2},
            ],
        }
        history = [
            {"detected": True, "focus_angle_deg": 152.0, "torso_tilt_deg": -4.0, "left_elbow_flare_deg": 14.0, "shoulder_shrug_ratio": 0.09},
            {"detected": True, "focus_angle_deg": 86.0, "torso_tilt_deg": 7.5, "left_elbow_flare_deg": 22.5, "shoulder_shrug_ratio": 0.14},
            {"detected": False},
        ]
        snapshot_json, _ = build_live_workout_context(
            active_exercise={"id": "dip", "name": "Dips"},
            preview_meta=None,
            preview_age_s=None,
            session=session,
            rep_status="",
            coach_warning="",
            telemetry=None,
            telemetry_age_s=None,
            hallmark_history=history,
        )
        data = json.loads(snapshot_json)
        self.assertEqual(data["exercise_set"]["min_rep_duration_s"], 1.6)
        self.assertEqual(data["exercise_set"]["max_rep_duration_s"], 2.4)
        self.assertEqual(data["exercise_set"]["avg_pause_s"], 1.2)
        hw = data["hallmark_window"]
        self.assertEqual(hw["samples"], 3)
        self.assertEqual(hw["detected_frames"], 2)
        self.assertEqual(hw["angle_min_deg"], 86.0)
        self.assertEqual(hw["angle_max_deg"], 152.0)
        self.assertEqual(hw["max_torso_tilt_deg"], 7.5)
        self.assertEqual(hw["max_elbow_flare_deg"], 22.5)
        self.assertEqual(hw["max_shoulder_shrug_ratio"], 0.14)


class GeminiLiveVisionLoopTests(unittest.TestCase):
    def _make_node(self):
        params = {}

        def declare_parameter(_self, name, default):
            params[name] = SimpleNamespace(value=default)

        def get_parameter(_self, name):
            return params[name]

        with (
            patch.object(Node, "__init__", return_value=None),
            patch.multiple(
                Node,
                declare_parameter=declare_parameter,
                get_parameter=get_parameter,
                create_publisher=lambda *args, **kwargs: Mock(),
                create_subscription=Mock(),
                get_logger=Mock(),
                create=True,
            ),
            patch.dict("os.environ", {"TRAINERBOT_ENABLE_GEMINI": "0"}),
        ):
            node = GeminiLiveNode()
        node.get_logger = Mock()
        return node

    def test_preview_prioritization_prefers_exercise_then_falls_back(self):
        node = self._make_node()
        ex_img = base64.b64encode(b"ex-jpeg").decode("ascii")
        vis_img = base64.b64encode(b"vis-jpeg").decode("ascii")

        with patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", side_effect=[10.0, 10.5, 11.2, 13.0]):
            node._on_exercise_preview(
                String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 92.0, "image": ex_img}))
            )
            node._on_elbow_preview(
                String(data=json.dumps({"exercise_id": None, "focus_angle_deg": 140.0, "image": vis_img}))
            )
            self.assertEqual(node._latest_frame_source, "exercise")
            self.assertEqual(node._latest_frame_b64, ex_img)

            # Stop exercise preview (no image / no exercise_id) clears priority immediately
            node._on_exercise_preview(String(data=json.dumps({"status": "Choose an exercise"})))
            node._on_elbow_preview(
                String(data=json.dumps({"exercise_id": None, "focus_angle_deg": 145.0, "image": vis_img}))
            )
            self.assertEqual(node._latest_frame_source, "vision")
            self.assertEqual(node._latest_frame_b64, vis_img)

    def test_english_only_config_and_tools(self):
        node = self._make_node()
        self.assertIn("ENGLISH ONLY", gemini_live_node.SYSTEM_INSTRUCTION)

        fake_types = SimpleNamespace(
            Modality=SimpleNamespace(AUDIO="AUDIO"),
            AudioTranscriptionConfig=lambda **kw: SimpleNamespace(**kw),
            Content=lambda **kw: SimpleNamespace(**kw),
            Part=lambda **kw: SimpleNamespace(**kw),
            SpeechConfig=lambda **kw: SimpleNamespace(**kw),
            VoiceConfig=lambda **kw: SimpleNamespace(**kw),
            PrebuiltVoiceConfig=lambda **kw: SimpleNamespace(**kw),
            Tool=lambda **kw: SimpleNamespace(**kw),
            FunctionDeclaration=lambda **kw: SimpleNamespace(**kw),
            SessionResumptionConfig=lambda **kw: SimpleNamespace(**kw),
            ContextWindowCompressionConfig=lambda **kw: SimpleNamespace(**kw),
            SlidingWindow=lambda **kw: SimpleNamespace(**kw),
            LiveConnectConfig=lambda **kw: SimpleNamespace(**kw),
        )
        with patch.object(gemini_live_node, "types", fake_types, create=True):
            cfg = node._build_live_config()

        self.assertEqual(cfg.speech_config.language_code, "en-GB")
        self.assertEqual(cfg.speech_config.voice_config.prebuilt_voice_config.voice_name, "Kore")
        decl_names = [d.name for d in cfg.tools[0].function_declarations]
        self.assertEqual(
            decl_names,
            ["start_exercise", "stop_exercise", "set_auto_framing", "analyze_workout_buffer"],
        )

    def test_tightened_stop_words_and_phrase_stops(self):
        node = self._make_node()
        node._handle_transcript("wait how many calories does this burn", is_offline=False)
        node.voice_cmd_pub.publish.assert_not_called()

        node._handle_transcript("at the end of the rep my back hurts", is_offline=False)
        for call in node.voice_cmd_pub.publish.call_args_list:
            self.assertNotEqual(call.args[0].data, "stop")

        node._handle_transcript("finish exercise now", is_offline=False)
        self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "stop")

        node.voice_cmd_pub.publish.reset_mock()
        node._last_stop_ts = -10.0
        node._handle_transcript("stop", is_offline=False)
        self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "stop")

    def test_on_demand_frame_buffer_and_tool_calls(self):
        node = self._make_node()
        imgs = [base64.b64encode(f"frame-{i}".encode()).decode("ascii") for i in range(5)]

        clock = [100.0]

        def advance_clock():
            return clock[0]

        with patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", side_effect=advance_clock):
            for i, img in enumerate(imgs):
                clock[0] = 100.0 + i * 1.2  # > frame_sample_sec (1.0s)
                node._on_exercise_preview(
                    String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 100.0 + i, "image": img}))
                )
            sampled = node._sample_buffered_frames(max_frames=3, max_age_s=15.0)
        self.assertEqual([b for _, b in sampled], [b"frame-0", b"frame-2", b"frame-4"])

        fake_types = SimpleNamespace(
            Blob=lambda **kw: SimpleNamespace(**kw),
            FunctionResponse=lambda **kw: SimpleNamespace(**kw),
        )

        async def run_tools():
            session = Mock()
            session.send_realtime_input = AsyncMock()
            session.send_tool_response = AsyncMock()
            send_lock = asyncio.Lock()

            tool_call = SimpleNamespace(
                function_calls=[
                    SimpleNamespace(id="c1", name="start_exercise", args={"exercise_id": "dip"}),
                    SimpleNamespace(id="c2", name="set_auto_framing", args={"enabled": True}),
                    SimpleNamespace(id="c3", name="analyze_workout_buffer", args={"include_frames": True}),
                    SimpleNamespace(id="c4", name="stop_exercise", args={}),
                ]
            )
            with (
                patch.object(gemini_live_node, "types", fake_types, create=True),
                patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", return_value=106.0),
                patch("trainerbot_rehab.laptop.gemini_live_node.asyncio.sleep", new_callable=AsyncMock),
            ):
                await node._handle_tool_call(session, send_lock, tool_call)
            return session

        session = asyncio.run(run_tools())
        selected_cmds = [c.args[0].data for c in node.selected_game_pub.publish.call_args_list]
        self.assertEqual(selected_cmds, ["dip", "start_follower", "no_game"])
        self.assertFalse(node.follow_pub.publish.call_args.args[0].data)
        self.assertGreaterEqual(session.send_realtime_input.await_count, 1)
        self.assertEqual(session.send_realtime_input.await_count, 4)  # max_analysis_frames=4
        resp_list = session.send_tool_response.await_args.kwargs["function_responses"]
        self.assertEqual([r.name for r in resp_list], ["start_exercise", "set_auto_framing", "analyze_workout_buffer", "stop_exercise"])
        self.assertEqual(resp_list[2].response["frames_sent"], 4)

    def test_confirmation_redundancy_and_no_prompt_bounce(self):
        node = self._make_node()
        # Sub-word BPE chunks must join without bogus spaces
        self.assertEqual(
            gemini_live_node._join_tx_chunks(["St", "op", " the", " exer", "cise"]),
            "Stop the exercise",
        )
        self.assertEqual(
            gemini_live_node._join_tx_chunks(["Ye", "s,", " pull", " ups"]),
            "Yes, pull ups",
        )

        # Idle audio_interrupt must NOT mute the upcoming AI response
        node._ai_speaking = False
        node._drop_current_ai_turn = False
        node._on_audio_interrupt(Bool(data=True))
        self.assertFalse(node._drop_current_ai_turn)

        # Simulate Gemini proposing pull-ups verbally in _receive_loop -> _pending_exercise = 'pull_up'
        proposed = gemini_live_node.mentioned_exercise(
            gemini_live_node._tokenize("pull ups build upper back strength would you like to start".lower())
        )
        self.assertEqual(proposed, "pull_up")
        node._pending_exercise = proposed

        # User confirms with "go ahead" -> emits pull_up without requiring GUI button click
        node._handle_transcript("go ahead", is_offline=False)
        self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "pull_up")
        self.assertIsNone(node._pending_exercise)

        # Online voice requests for routine / details / form must NOT bounce to voice_cmd_pub or analysis_burst
        node.voice_cmd_pub.publish.reset_mock()
        while not node._outbound_queue.empty():
            node._outbound_queue.get_nowait()
        for phrase in ("suggest a routine", "explain how to do this", "how is my form on camera right now"):
            node._handle_transcript(phrase, is_offline=False)
        node.voice_cmd_pub.publish.assert_not_called()
        queued_kinds = []
        while not node._outbound_queue.empty():
            queued_kinds.append(node._outbound_queue.get_nowait()[0])
        self.assertNotIn("analysis_burst", queued_kinds)

        # Offline mode MUST still dispatch routine/details via voice_cmd_pub
        node._handle_transcript("suggest a routine", is_offline=True)
        self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "suggest_routine")
        node._handle_transcript("explain details", is_offline=True)
        self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "more_details")

        # GUI active_exercise change clears pending verbal exercise
        node._pending_exercise = "dip"
        node._on_active_exercise(String(data=json.dumps({"id": "pull_up", "name": "Pull-ups"})))
        self.assertIsNone(node._pending_exercise)

    def test_flexible_stop_phrases_and_phantom_exercise_guards(self):
        node = self._make_node()
        for phrase in ("end the session", "finish the exercise", "i'm done", "stop please"):
            with self.subTest(stop_phrase=phrase):
                node.voice_cmd_pub.publish.reset_mock()
                node._last_stop_ts = -10.0
                node._handle_transcript(phrase, is_offline=False)
                self.assertEqual(node.voice_cmd_pub.publish.call_args.args[0].data, "stop")

        for non_exercise in ("my shoulder hurts today", "relax your shoulders", "let's start talking"):
            with self.subTest(non_exercise=non_exercise):
                node.voice_cmd_pub.publish.reset_mock()
                node._pending_exercise = None
                node._handle_transcript(non_exercise, is_offline=False)
                node.voice_cmd_pub.publish.assert_not_called()
                self.assertIsNone(node._pending_exercise)

    def test_reliable_stop_deduplication_and_ai_suppression(self):
        node = self._make_node()
        node._ai_speaking = True
        node._pending_audio = [b"pcm-old"]
        node._pending_output_tx = ["old chunk"]
        node._output_tx_buf = ["old reply"]

        with patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", side_effect=[20.0, 20.5, 22.0]):
            first = node._trigger_reliable_stop("User voice", "stop")
            second = node._trigger_reliable_stop("Gemini tool", "stop_exercise")
            third = node._trigger_reliable_stop("User voice", "stop again")

        self.assertTrue(first)
        self.assertFalse(second)  # Deduplicated within 1.2s window
        self.assertTrue(third)
        self.assertTrue(node._drop_current_ai_turn)
        self.assertGreater(node._suppress_ai_audio_until, 20.0)
        self.assertEqual(node.voice_cmd_pub.publish.call_count, 2)
        self.assertEqual(node.selected_game_pub.publish.call_args.args[0].data, "no_game")

    def test_detected_form_issues_and_landmark_asymmetry_head_tilt(self):
        from trainerbot_rehab.common.joint_angles import build_anonymized_landmark_summary

        # Build synthetic landmarks with uneven shoulders, asymmetric elbows, and shifted head
        pts = [SimpleNamespace(x=0.5, y=0.5, visibility=0.9) for _ in range(33)]
        pts[0] = SimpleNamespace(x=0.72, y=0.25, visibility=0.95)   # nose shifted right
        pts[11] = SimpleNamespace(x=0.40, y=0.40, visibility=0.95)  # left shoulder
        pts[12] = SimpleNamespace(x=0.60, y=0.48, visibility=0.95)  # right shoulder lower -> tilt & shrug
        pts[13] = SimpleNamespace(x=0.25, y=0.50, visibility=0.95)  # left elbow flared
        pts[15] = SimpleNamespace(x=0.35, y=0.32, visibility=0.95)  # left wrist bent tightly
        pts[14] = SimpleNamespace(x=0.60, y=0.60, visibility=0.95)  # right elbow down
        pts[16] = SimpleNamespace(x=0.60, y=0.78, visibility=0.95)  # right wrist straight (~180 deg)
        pts[23] = SimpleNamespace(x=0.42, y=0.75, visibility=0.95)
        pts[24] = SimpleNamespace(x=0.58, y=0.75, visibility=0.95)

        summary = build_anonymized_landmark_summary(pts, [11, 13, 15], min_visibility=0.5)
        self.assertIsNotNone(summary["elbow_asymmetry_deg"])
        self.assertGreater(summary["elbow_asymmetry_deg"], 20.0)
        self.assertIsNotNone(summary["head_tilt_offset"])
        self.assertGreater(abs(summary["head_tilt_offset"]), 0.28)

        bad_json, _ = build_live_workout_context(
            active_exercise={"id": "pull_up", "name": "Pull-ups"},
            preview_meta=None,
            preview_age_s=None,
            session=None,
            rep_status="",
            coach_warning="",
            telemetry=summary,
            telemetry_age_s=1.0,
        )
        bad_ctx = json.loads(bad_json)
        issues_joined = " | ".join(bad_ctx["detected_form_issues"])
        self.assertIn("tilted", issues_joined)
        self.assertIn("uneven", issues_joined)
        self.assertIn("flaring", issues_joined)
        self.assertIn("Head/neck", issues_joined)

        clean = {
            "detected": True,
            "focus_angle_deg": 150.0,
            "left_elbow_deg": 150.0,
            "right_elbow_deg": 152.0,
            "elbow_asymmetry_deg": 2.0,
            "left_elbow_flare_deg": 12.0,
            "right_elbow_flare_deg": 10.0,
            "shoulder_shrug_ratio": 0.04,
            "head_tilt_offset": 0.02,
            "torso_tilt_deg": 2.0,
            "spine_lean_deg": 3.0,
        }
        clean_json, _ = build_live_workout_context(
            active_exercise={"id": "pull_up", "name": "Pull-ups"},
            preview_meta=None,
            preview_age_s=None,
            session=None,
            rep_status="",
            coach_warning="",
            telemetry=clean,
            telemetry_age_s=1.0,
        )
        clean_ctx = json.loads(clean_json)
        self.assertEqual(clean_ctx["detected_form_issues"], [])

    def test_audio_in_gated_while_ai_or_speaker_busy_and_holdoff(self):
        node = self._make_node()
        node._gemini_online = True
        pcm = UInt8MultiArray(data=[1, 2, 3, 4])

        # 1. Blocked while _ai_speaking is True
        node._ai_speaking = True
        node._on_audio_in(pcm)
        self.assertTrue(node._outbound_queue.empty())

        # 2. Blocked while _speaker_busy is True and within 0.85s tail holdoff after False
        node._ai_speaking = False
        clock = [100.0]
        with patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", side_effect=lambda: clock[0]):
            node._on_speaker_busy(Bool(data=True))   # t=100.0
            clock[0] = 100.1
            node._on_audio_in(pcm)                  # t=100.1 -> busy
            self.assertTrue(node._outbound_queue.empty())
            clock[0] = 100.5
            node._on_speaker_busy(Bool(data=False))  # t=100.5 -> resets last_speaker_busy_ts
            clock[0] = 100.9
            node._on_audio_in(pcm)                   # t=100.9 -> within 0.85s holdoff
            self.assertTrue(node._outbound_queue.empty())
            clock[0] = 101.5
            node._on_audio_in(pcm)                   # t=101.5 -> holdoff expired -> queued!
            self.assertFalse(node._outbound_queue.empty())
            kind, payload = node._outbound_queue.get_nowait()
            self.assertEqual(kind, "audio")
            self.assertEqual(payload, bytes([1, 2, 3, 4]))


@unittest.skipUnless(HAS_CV2, "OpenCV + NumPy required for AutoLuminosity test")
class AutoLuminosityTests(unittest.TestCase):
    def test_dark_bright_deadband_and_all_black_frames(self):
        norm = AutoLuminosity()
        black = np.zeros((64, 64, 3), dtype=np.uint8)
        self.assertIs(norm.adjust(black), black)

        dark = np.full((64, 64, 3), 35, dtype=np.uint8)
        brightened = norm.adjust(dark)
        self.assertGreater(float(brightened.mean()), 70.0)

        norm_bright = AutoLuminosity()
        bright = np.full((64, 64, 3), 235, dtype=np.uint8)
        dimmed = norm_bright.adjust(bright)
        self.assertLess(float(dimmed.mean()), 225.0)

        norm_mid = AutoLuminosity()
        mid = np.full((64, 64, 3), 125, dtype=np.uint8)
        self.assertIs(norm_mid.adjust(mid), mid)


class SpeakerInterruptTests(unittest.TestCase):
    def _make_speaker(self):
        params = {}

        def declare_parameter(_self, name, default):
            params[name] = SimpleNamespace(value=default)

        def get_parameter(_self, name):
            return params[name]

        with (
            patch.object(Node, "__init__", return_value=None),
            patch.multiple(
                Node,
                declare_parameter=declare_parameter,
                get_parameter=get_parameter,
                create_publisher=lambda *args, **kwargs: Mock(),
                create_subscription=Mock(),
                get_logger=Mock(),
                create=True,
            ),
            patch("trainerbot_rehab.robot.speaker_node.threading.Thread"),
        ):
            sp = SpeakerNode()
        sp.get_logger = Mock()
        return sp

    def test_interrupt_mutes_stale_pcm_terminates_tts_and_keeps_speech_lock(self):
        sp = self._make_speaker()
        sp._speech_lock.acquire()
        sp._active_sources = 1
        fake_tts = Mock()
        fake_tts.poll.return_value = None
        sp._tts_procs.append(fake_tts)
        sp._pcm_queue.put_nowait(b"stale-pcm")
        sp._tts_queue.put_nowait("stale-tts")

        with patch("trainerbot_rehab.robot.speaker_node.time.monotonic", side_effect=[50.0, 50.1, 50.6]):
            sp._on_interrupt(Bool(data=True))
            sp.busy_pub.publish.assert_not_called()  # Keeps speaker_busy=True while worker cleans up
            sp._on_pcm_chunk(UInt8MultiArray(data=[1, 2, 3, 4]))  # Dropped during 0.45s mute window
            self.assertTrue(sp._pcm_queue.empty())
            self.assertTrue(sp._tts_queue.empty())
            sp._on_pcm_chunk(UInt8MultiArray(data=[5, 6, 7, 8]))  # Accepted after mute expires
            self.assertFalse(sp._pcm_queue.empty())

        sp._active_sources = 0
        sp._on_interrupt(Bool(data=True))
        self.assertFalse(sp.busy_pub.publish.call_args.args[0].data)
        fake_tts.terminate.assert_called_once()
        self.assertTrue(sp._speech_lock.locked())  # Never released cross-thread
        sp._speech_lock.release()


if __name__ == "__main__":
    unittest.main()
