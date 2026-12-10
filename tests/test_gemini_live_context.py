"""Tests for Gemini Live camera-frame + workout telemetry parallel streaming."""

import asyncio
import base64
import json
import sys
import types as py_types
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


def _import_gemini_live_with_optional_ros_stubs():
    """Import gemini_live_node cleanly even on non-ROS machines without polluting sys.modules."""
    try:
        import rclpy  # noqa: F401
        from std_msgs.msg import Bool, String, UInt8MultiArray  # noqa: F401
        from rclpy.node import Node as _RosNode
        from std_msgs.msg import String as _RosString
        from trainerbot_rehab.laptop import gemini_live_node as _gl_mod
        return _RosNode, _RosString, _gl_mod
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
        return _StubNode, _Msg, _gl_mod
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


Node, String, gemini_live_node = _import_gemini_live_with_optional_ros_stubs()
GeminiLiveNode = gemini_live_node.GeminiLiveNode
build_live_workout_context = gemini_live_node.build_live_workout_context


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

    def test_vision_context_loop_sends_video_and_silent_telemetry_and_survives_client_content_err(self):
        node = self._make_node()
        node._mic_active = True
        jpeg_bytes = b"\xff\xd8\xff\xe0test-jpeg"
        b64_img = base64.b64encode(jpeg_bytes).decode("ascii")

        fake_types = SimpleNamespace(
            Blob=lambda **kw: SimpleNamespace(**kw),
            Content=lambda **kw: SimpleNamespace(**kw),
            Part=lambda **kw: SimpleNamespace(**kw),
        )
        clock = [100.0]

        async def run_scenario():
            node._on_active_exercise(String(data=json.dumps({"id": "pull_up", "name": "Pull-ups"})))
            node._on_exercise_preview(
                String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 95.0, "image": b64_img}))
            )

            session = Mock()
            session.send_realtime_input = AsyncMock()
            session.send_client_content = AsyncMock(side_effect=[None, RuntimeError("unsupported")])
            send_lock = asyncio.Lock()

            sleep_calls = 0

            async def fake_sleep(_sec):
                nonlocal sleep_calls
                sleep_calls += 1
                clock[0] += 2.5
                if sleep_calls == 1:
                    # During AI speaking, nothing should be sent
                    node._ai_speaking = True
                    node._on_exercise_preview(
                        String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 80.0, "image": b64_img}))
                    )
                elif sleep_calls == 2:
                    # Resume and push an updated frame + rep count so send_client_content hits RuntimeError
                    node._ai_speaking = False
                    node._on_exercise_session(
                        String(data=json.dumps({"exercise": "pull_up", "status": "active", "rep_count": 1, "reps": []}))
                    )
                    node._on_exercise_preview(
                        String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 75.0, "image": b64_img}))
                    )
                elif sleep_calls == 3:
                    # Subsequent frame still streams after send_client_content is disabled
                    node._on_exercise_preview(
                        String(data=json.dumps({"exercise_id": "pull_up", "angle_degrees": 150.0, "image": b64_img}))
                    )
                else:
                    node._stop_event.set()

            with (
                patch.object(gemini_live_node, "types", fake_types, create=True),
                patch("trainerbot_rehab.laptop.gemini_live_node.time.monotonic", side_effect=lambda: clock[0]),
                patch("trainerbot_rehab.laptop.gemini_live_node.asyncio.sleep", side_effect=fake_sleep),
            ):
                await node._vision_context_loop(session, send_lock)

            return session

        session = asyncio.run(run_scenario())
        self.assertEqual(session.send_realtime_input.await_count, 3)
        video_blob = session.send_realtime_input.await_args_list[0].kwargs["video"]
        self.assertEqual(video_blob.data, jpeg_bytes)
        self.assertEqual(video_blob.mime_type, "image/jpeg")

        self.assertEqual(session.send_client_content.await_count, 2)
        first_cc = session.send_client_content.await_args_list[0].kwargs
        self.assertFalse(first_cc["turn_complete"])
        self.assertIn("[LIVE_WORKOUT_TELEMETRY]", first_cc["turns"].parts[0].text)
        self.assertFalse(node._client_content_supported)


if __name__ == "__main__":
    unittest.main()
