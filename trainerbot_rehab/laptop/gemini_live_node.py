#!/usr/bin/env python3
"""Gemini Live API (`gemini-3.8-live`) bidirectional voice & coaching node.

Runs on the Laptop Brain using the `google-genai` SDK (`>= 2.3.0`).
- Loads `GEMINI_API_KEY` safely from `.env` (never hardcodes or logs keys).
- Streams 16 kHz mic PCM from `/trainerbot/audio_in` to Gemini Live.
- Streams 24 kHz spoken audio back to `/trainerbot/audio_out` for the Pi speaker.
- An online session can send microphone audio and exercise measurements.
  Local Vosk recognition works without an online session or API key.
"""

import asyncio
import base64
import collections
import json
import os
import queue
import re
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String, UInt8MultiArray
from trainerbot_rehab.laptop.voice_commands import (
    command_from_words,
    is_confirmation,
    is_stop_phrase,
    mentioned_exercise,
)

try:
    import vosk
    HAS_VOSK = True
except ImportError:
    HAS_VOSK = False

try:
    from google import genai
    from google.genai import types
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False


SYSTEM_INSTRUCTION = (
    "LANGUAGE RULE (MANDATORY): RESPOND IN ENGLISH ONLY. Always interpret user speech as English and "
    "always speak and transcribe strictly in English. Never switch to Spanish, German, or any other language. "
    "You are TrainerBot, a warm, safety-first physical rehabilitation personal trainer running on a TurtleBot3 Burger. "
    "Supported exercises: Pull-ups (pull_up), Dips (dip), and Seated Forward Lean (core_reach) on the main dashboard "
    "(which track repetitions and generate PDF reports automatically), as well as Left/Right Elbow Flexion "
    "(left_elbow_flexion, right_elbow_flexion), Seated Shoulder Raise (shoulder_abduction), and Seated Core Reach "
    "(seated_core_lean) when requested. "
    "Respond naturally and concisely (1-3 spoken sentences) to whatever the user asks without following a rigid script. "
    "Tools: call start_exercise(exercise_id) when the user asks to start or confirms an exercise; call stop_exercise() "
    "whenever the user asks to stop, pause, finish, or end the exercise; call set_auto_framing(enabled) when asked about "
    "tracking/framing; call analyze_workout_buffer(include_frames=True) whenever asked about current posture, form, or "
    "what is on camera, and analyze_workout_buffer(include_frames=False) when asked about reps, pace, or calories. "
    "HONEST POSTURE COACHING: Never claim posture looks good or perfect if the camera frames or telemetry "
    "(detected_form_issues, torso_tilt_deg, spine_lean_deg, elbow_asymmetry_deg, shoulder_shrug_ratio, "
    "elbow_flare_deg, head_tilt_offset) show an imbalance or fault — clearly name the specific fault you observe and "
    "give one practical correction. Never ask for or store personally identifiable medical data."
)

STOP_WORDS = frozenset({"stop", "halt", "freeze", "abort"})

_VALID_EXERCISES = (
    "pull_up",
    "dip",
    "core_reach",
    "left_elbow_flexion",
    "right_elbow_flexion",
    "shoulder_abduction",
    "seated_core_lean",
)
_VALID_EXERCISE_SET = frozenset(_VALID_EXERCISES)

WAKE_WORDS = frozenset({
    "turtle", "turtles", "turtlebot", "tertle", "turtel", "turdle", "tortle",
    "tirtle", "toddle", "total", "hurdle", "myrtle", "curdle", "girdle",
    "tortoise", "terrible", "trouble", "table", "bottle", "title", "battle", "rattle",
    "portal", "trainerbot", "trainer", "robot", "bot", "buddy", "coach", "hello", "hey",
})

WAKE_PHRASES = (
    "turtle bot", "trainer bot", "hey bot", "hey coach", "hey robot",
    "hey turtle", "hi turtle", "ok turtle", "hello bot",
)


def _tokenize(lower_text: str) -> list[str]:
    return re.findall(r"[a-z]+", lower_text)


def _join_tx_chunks(chunks: list[str]) -> str:
    """Join streaming sub-word transcription fragments without splitting BPE tokens."""
    return re.sub(r"\s+", " ", "".join(c for c in chunks if c)).strip()


_LANDMARK_CONTEXT_KEYS = (
    "detected",
    "focus_angle_deg",
    "left_elbow_deg",
    "right_elbow_deg",
    "elbow_asymmetry_deg",
    "left_elbow_flare_deg",
    "right_elbow_flare_deg",
    "shoulder_shrug_ratio",
    "head_tilt_offset",
    "torso_tilt_deg",
    "spine_lean_deg",
    "distance_m",
)


def build_live_workout_context(
    active_exercise: dict | None,
    preview_meta: dict | None,
    preview_age_s: float | None,
    session: dict | None,
    rep_status: str,
    coach_warning: str,
    telemetry: dict | None,
    telemetry_age_s: float | None,
    hallmark_history: list[dict] | None = None,
) -> tuple[str | None, tuple]:
    """Build a compact JSON workout context and priority change key for Gemini Live."""
    fresh_preview = (
        preview_meta is not None and preview_age_s is not None and preview_age_s <= 10.0
    )
    fresh_telemetry = (
        telemetry is not None and telemetry_age_s is not None and telemetry_age_s <= 6.0
    )
    meaningful_rep_status = (
        rep_status.strip()
        if rep_status and rep_status.strip() != "No guided exercise in progress"
        else ""
    )
    clean_warning = coach_warning.strip() if coach_warning else ""
    has_history = bool(hallmark_history)

    if not any(
        (active_exercise, fresh_preview, session, meaningful_rep_status, clean_warning, fresh_telemetry, has_history)
    ):
        return None, ()

    ctx: dict[str, object] = {}
    if active_exercise:
        ex_info = {
            k: active_exercise.get(k)
            for k in ("id", "name")
            if active_exercise.get(k) is not None
        }
        ctx["active_exercise"] = ex_info or "Idle"
    else:
        ctx["active_exercise"] = "Idle"

    if fresh_preview and preview_meta is not None:
        cam_ctx = {
            k: preview_meta[k]
            for k in ("source", "status", "angle_deg", "follow_active")
            if preview_meta.get(k) is not None
        }
        if cam_ctx:
            ctx["camera_preview"] = cam_ctx

    if session:
        ex_set: dict[str, object] = {}
        ex_name = session.get("exercise_name") or session.get("exercise")
        if ex_name is not None:
            ex_set["exercise_name"] = ex_name
        for key in ("status", "rep_count", "elapsed_seconds", "counting_rule"):
            if session.get(key) is not None:
                ex_set[key] = session[key]
        reps = session.get("reps")
        if isinstance(reps, list) and reps:
            durations = [
                float(r["duration_seconds"])
                for r in reps
                if isinstance(r, dict) and r.get("duration_seconds") is not None
            ]
            if durations:
                ex_set["avg_rep_duration_s"] = round(sum(durations) / len(durations), 2)
                ex_set["min_rep_duration_s"] = round(min(durations), 2)
                ex_set["max_rep_duration_s"] = round(max(durations), 2)
            pauses = [
                float(r["pause_seconds"])
                for r in reps
                if isinstance(r, dict) and r.get("pause_seconds") is not None
            ]
            if pauses:
                ex_set["avg_pause_s"] = round(sum(pauses) / len(pauses), 2)
            last_raw = reps[-1]
            if isinstance(last_raw, dict):
                last_rep = {
                    k: last_raw[k]
                    for k in ("number", "duration_seconds", "pause_seconds", "interval_seconds")
                    if last_raw.get(k) is not None
                }
                if last_rep:
                    ex_set["last_rep"] = last_rep
            recent_reps = []
            for r in reps[-3:]:
                if isinstance(r, dict):
                    item = {
                        k: r[k]
                        for k in ("number", "duration_seconds", "pause_seconds")
                        if r.get(k) is not None
                    }
                    if item:
                        recent_reps.append(item)
            if recent_reps:
                ex_set["recent_reps"] = recent_reps
        if ex_set:
            ctx["exercise_set"] = ex_set

    if meaningful_rep_status:
        ctx["guided_rep_status"] = meaningful_rep_status
    if clean_warning:
        ctx["posture_warning"] = clean_warning

    if fresh_telemetry and telemetry is not None:
        lm_ctx = {
            k: telemetry[k]
            for k in _LANDMARK_CONTEXT_KEYS
            if telemetry.get(k) is not None
        }
        if lm_ctx:
            ctx["landmarks"] = lm_ctx

    hw: dict[str, object] = {}
    if hallmark_history:
        hw = {
            "samples": len(hallmark_history),
            "detected_frames": sum(1 for h in hallmark_history if isinstance(h, dict) and h.get("detected")),
        }
        angles = [
            float(h["focus_angle_deg"])
            for h in hallmark_history
            if isinstance(h, dict) and h.get("focus_angle_deg") is not None
        ]
        if angles:
            hw["angle_min_deg"] = round(min(angles), 1)
            hw["angle_max_deg"] = round(max(angles), 1)
        tilts = [
            abs(float(h["torso_tilt_deg"]))
            for h in hallmark_history
            if isinstance(h, dict) and h.get("torso_tilt_deg") is not None
        ]
        if tilts:
            hw["max_torso_tilt_deg"] = round(max(tilts), 1)
        flares = [
            float(h[k])
            for h in hallmark_history
            if isinstance(h, dict)
            for k in ("left_elbow_flare_deg", "right_elbow_flare_deg")
            if h.get(k) is not None
        ]
        if flares:
            hw["max_elbow_flare_deg"] = round(max(flares), 1)
        shrugs = [
            float(h["shoulder_shrug_ratio"])
            for h in hallmark_history
            if isinstance(h, dict) and h.get("shoulder_shrug_ratio") is not None
        ]
        if shrugs:
            hw["max_shoulder_shrug_ratio"] = round(max(shrugs), 3)
        ctx["hallmark_window"] = hw

    if fresh_telemetry or hallmark_history:
        active_id = (
            active_exercise.get("id")
            if active_exercise
            else (session.get("exercise") if session else None)
        )
        issues: list[str] = []
        t_cur = telemetry if (fresh_telemetry and telemetry is not None) else {}
        if fresh_telemetry and not t_cur.get("detected"):
            issues.append("Body landmarks are partially out of frame or not clearly visible")
        elif hallmark_history and hw.get("detected_frames", 0) < len(hallmark_history) * 0.5:
            issues.append("Tracking lost on more than half of recent frames — check framing")

        cur_tilt = abs(float(t_cur["torso_tilt_deg"])) if t_cur.get("torso_tilt_deg") is not None else None
        hw_tilt = float(hw["max_torso_tilt_deg"]) if hw.get("max_torso_tilt_deg") is not None else None
        if (cur_tilt is not None and cur_tilt > 12.0) or (hw_tilt is not None and hw_tilt > 14.0):
            rep_tilt = cur_tilt if (cur_tilt is not None and cur_tilt > 12.0) else hw_tilt
            issues.append(f"Shoulders/torso are tilted unevenly ({rep_tilt:.1f} deg off level)")

        if active_id not in ("core_reach", "seated_core_lean") and t_cur.get("spine_lean_deg") is not None:
            lean_val = abs(float(t_cur["spine_lean_deg"]))
            if lean_val > 15.0:
                issues.append(f"Torso is leaning off vertical ({lean_val:.1f} deg)")

        if t_cur.get("elbow_asymmetry_deg") is not None:
            asym_val = float(t_cur["elbow_asymmetry_deg"])
            if asym_val > 20.0:
                l_e = t_cur.get("left_elbow_deg")
                r_e = t_cur.get("right_elbow_deg")
                if l_e is not None and r_e is not None:
                    issues.append(
                        f"Left and right arms are uneven ({float(l_e):.0f} deg vs {float(r_e):.0f} deg, "
                        f"{asym_val:.0f} deg difference)"
                    )
                else:
                    issues.append(f"Left and right arms are uneven ({asym_val:.0f} deg difference)")

        cur_shrug = float(t_cur["shoulder_shrug_ratio"]) if t_cur.get("shoulder_shrug_ratio") is not None else None
        hw_shrug = float(hw["max_shoulder_shrug_ratio"]) if hw.get("max_shoulder_shrug_ratio") is not None else None
        if (cur_shrug is not None and cur_shrug > 0.18) or (hw_shrug is not None and hw_shrug > 0.20):
            rep_shrug = cur_shrug if (cur_shrug is not None and cur_shrug > 0.18) else hw_shrug
            issues.append(f"Shoulders look shrugged or uneven (ratio {rep_shrug:.2f})")

        if active_id != "shoulder_abduction":
            cur_flares = [
                float(t_cur[k])
                for k in ("left_elbow_flare_deg", "right_elbow_flare_deg")
                if t_cur.get(k) is not None
            ]
            cur_flare = max(cur_flares) if cur_flares else None
            hw_flare = float(hw["max_elbow_flare_deg"]) if hw.get("max_elbow_flare_deg") is not None else None
            if (cur_flare is not None and cur_flare > 45.0) or (hw_flare is not None and hw_flare > 45.0):
                rep_flare = cur_flare if (cur_flare is not None and cur_flare > 45.0) else hw_flare
                issues.append(f"Elbows are flaring wide ({rep_flare:.0f} deg from vertical)")

        if t_cur.get("head_tilt_offset") is not None:
            head_off = abs(float(t_cur["head_tilt_offset"]))
            if head_off > 0.28:
                issues.append(f"Head/neck is shifted off-center relative to shoulders (offset {head_off:.2f})")

        ctx["detected_form_issues"] = issues

    priority_key = (
        active_exercise.get("id") if active_exercise else None,
        session.get("status") if session else None,
        session.get("rep_count") if session else None,
        meaningful_rep_status,
        clean_warning,
    )
    return json.dumps(ctx, separators=(",", ":")), priority_key


def _matches_stop_word(lower_text: str, tokens: list[str]) -> bool:
    return any(tok in STOP_WORDS for tok in tokens)


def _matches_wake_word(lower_text: str, tokens: list[str]) -> bool:
    if any(phrase in lower_text for phrase in WAKE_PHRASES):
        return True
    return any(
        tok in WAKE_WORDS or tok.startswith(("turt", "tortl"))
        for tok in tokens
    )


def _load_env_safely():
    """Search common workspace locations for .env without overwriting existing env vars."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return None  # Exported variables work without python-dotenv.
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(os.getcwd(), ".env"),
        os.path.normpath(os.path.join(here, "..", "..", ".env")),
        os.path.expanduser("~/turtlebot3_ws/.env"),
        os.path.expanduser("~/turtlebot3_ws/src/trainerbot_rehab/.env"),
    ]
    for path in candidates:
        if os.path.exists(path):
            load_dotenv(path, override=False)
            return path
    load_dotenv(override=False)
    return None


class GeminiLiveNode(Node):
    """Manages an async Gemini 3.8 Live WebSocket session bridged to ROS 2."""

    def __init__(self):
        super().__init__("gemini_live_node")

        # A saved API key alone must never start a billable session.
        cloud_requested = os.environ.get("TRAINERBOT_ENABLE_GEMINI") == "1"
        env_file = _load_env_safely() if cloud_requested else None
        self.declare_parameter("model", os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live"))
        self.declare_parameter("enable_video", True)
        self.declare_parameter("language_code", "en-GB")
        self.declare_parameter("voice_name", "Kore")
        self.declare_parameter("frame_buffer_size", 6)
        self.declare_parameter("frame_sample_sec", 1.0)
        self.declare_parameter("max_analysis_frames", 4)
        self.model = str(self.get_parameter("model").value)
        self.enable_video = bool(self.get_parameter("enable_video").value)
        self.language_code = str(self.get_parameter("language_code").value).strip()
        self.voice_name = str(self.get_parameter("voice_name").value).strip()
        self.frame_buffer_size = max(2, min(12, int(self.get_parameter("frame_buffer_size").value)))
        self.frame_sample_sec = max(0.25, min(5.0, float(self.get_parameter("frame_sample_sec").value)))
        self.max_analysis_frames = max(1, min(4, int(self.get_parameter("max_analysis_frames").value)))
        self.api_key = os.getenv("GEMINI_API_KEY", "").strip()

        # Publishers
        self.audio_out_pub = self.create_publisher(UInt8MultiArray, "/trainerbot/audio_out", 50)
        self.interrupt_pub = self.create_publisher(Bool, "/trainerbot/audio_interrupt", 10)
        online_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.coach_msg_pub = self.create_publisher(String, "/trainerbot/coach_message", 10)
        self.voice_cmd_pub = self.create_publisher(String, "/trainerbot/voice_command", 10)
        self.selected_game_pub = self.create_publisher(String, "/trainerbot/selected_game", 10)
        self.user_transcript_pub = self.create_publisher(String, "/trainerbot/user_transcript", 10)
        self.sound_pub = self.create_publisher(String, "/trainerbot/play_sound", 10)
        self.follow_pub = self.create_publisher(Bool, "/trainerbot/follow_enable", 10)
        self.tts_pub = self.create_publisher(String, "/trainerbot/tts_text", 10)
        self.gemini_online_pub = self.create_publisher(Bool, "/trainerbot/gemini_online", online_qos)
        self.ai_state_pub = self.create_publisher(String, "/trainerbot/ai_state", online_qos)
        self.gemini_online_pub.publish(Bool(data=False))
        self.ai_state_pub.publish(String(data="offline"))

        # Subscriptions
        preview_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )
        session_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        active_ex_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(UInt8MultiArray, "/trainerbot/audio_in", self._on_audio_in, 50)
        self.create_subscription(String, "/trainerbot/gemini_prompt", self._on_prompt, 10)
        self.create_subscription(String, "/trainerbot/anonymized_landmarks", self._on_landmarks, 10)
        self.create_subscription(Bool, "/trainerbot/mic_active", self._on_mic_active, 10)
        self.create_subscription(String, "/trainerbot/exercises/preview", self._on_exercise_preview, preview_qos)
        self.create_subscription(String, "/trainerbot/elbow_preview", self._on_elbow_preview, preview_qos)
        self.create_subscription(String, "/trainerbot/exercises/session", self._on_exercise_session, session_qos)
        self.create_subscription(String, "/trainerbot/active_exercise", self._on_active_exercise, active_ex_qos)
        self.create_subscription(String, "/trainerbot/rep_status", self._on_rep_status, 10)
        self.create_subscription(String, "/trainerbot/coach_warning", self._on_coach_warning, 10)
        self.create_subscription(Bool, "/trainerbot/audio_interrupt", self._on_audio_interrupt, 10)
        self.create_subscription(Bool, "/trainerbot/speaker_busy", self._on_speaker_busy, 10)

        self._outbound_queue: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=300)
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._latest_telemetry: dict | None = None
        self._latest_telemetry_ts = 0.0
        self._latest_frame_b64: str | None = None
        self._latest_frame_source: str = ""
        self._latest_frame_ts: float = 0.0
        self._latest_frame_seq: int = 0
        self._latest_exercise_preview_ts: float = 0.0
        self._latest_preview_meta: dict | None = None
        self._latest_preview_meta_ts: float = 0.0
        self._latest_session: dict | None = None
        self._active_exercise: dict | None = None
        self._latest_rep_status: str = ""
        self._latest_coach_warning: str = ""
        self._logged_first_audio_in = False
        self._logged_first_frame = False
        self._logged_first_video_sent = False
        self._client_content_supported = True
        self._use_language_code = True
        self._tools_supported = True
        self._force_frame_refresh = False
        self._frame_buffer: collections.deque[tuple[float, str, str, float | None]] = collections.deque(
            maxlen=self.frame_buffer_size
        )
        self._last_frame_sample_ts = 0.0
        self._hallmark_buffer: collections.deque[tuple[float, dict]] = collections.deque(maxlen=12)
        self._last_hallmark_sample_ts = 0.0
        self._last_burst_queued_ts = 0.0
        self._last_burst_sent_ts = 0.0
        self._mic_active = False
        self._prompt_active_until = 0.0
        self._reply_allowed_until = 0.0
        self._cooldown_until = 0.0
        self._connect_timestamps = collections.deque(maxlen=6)
        self._backoff_sec = 2.0
        self._last_wake_chime = 0.0
        self._last_offline_stop = 0.0
        self._last_offline_cmd_time = 0.0
        self._last_offline_cmd = ""
        self._last_partial = ""
        self._last_coach_pub_ts = 0.0
        self._last_user_tx_pub_ts = 0.0
        self._pending_audio: list[bytes] = []
        self._input_tx_buf: list[str] = []
        self._output_tx_buf: list[str] = []
        self._pending_output_tx: list[str] = []
        self._last_input_tx_time = 0.0
        self._stop_fired_this_turn = False
        self._wake_fired_this_turn = False
        self._cmd_fired_this_turn: str | None = None
        self._pending_exercise: str | None = None
        self._resumption_handle: str | None = None
        self._quota_limited = False
        self._ai_speaking = False
        self._speaker_busy = False
        self._last_speaker_busy_ts = 0.0
        self._echo_holdoff_sec = 0.85
        self._drop_current_ai_turn = False
        self._suppress_ai_audio_until = 0.0
        self._last_stop_ts = -10.0
        self._gemini_online = False
        self._gemini_configured = bool(cloud_requested and HAS_GENAI and self.api_key and self.api_key != "your_api_key_here")
        self._vosk_lock = threading.Lock()
        self._vosk_recognizer = self._init_vosk()

        if not self._gemini_configured:
            self.get_logger().warn(
                "Using local voice commands. Online Gemini Live is disabled or unavailable."
            )
        else:
            # Mark ready for on-demand sessions; flips False if network/quota fails.
            self.gemini_online_pub.publish(Bool(data=True))
            self.get_logger().info(
                f"gemini_live_node starting (model={self.model}, on_demand=True, env_loaded={env_file is not None})"
            )
            self._worker = threading.Thread(target=self._run_async_loop, daemon=True)
            self._worker.start()

    def _init_vosk(self):
        """Initialize optional offline Vosk recognizer for no-WiFi lab operation."""
        model_dir = os.getenv("VOSK_MODEL_PATH") or os.path.expanduser("~/.cache/trainerbot_vosk/model")
        if not HAS_VOSK:
            self.get_logger().info(
                "Offline Vosk STT not installed (optional: pip install vosk && python3 scripts/precache_uk_voice.py --with-vosk)."
            )
            return None
        if not os.path.isdir(model_dir):
            self.get_logger().info(
                f"No offline Vosk model at {model_dir} (optional: run precache_uk_voice.py --with-vosk)."
            )
            return None
        try:
            vosk.SetLogLevel(-1)
            model = vosk.Model(model_dir)
            rec = vosk.KaldiRecognizer(model, 16000)
            self.get_logger().info(f"Offline Vosk STT ready ({model_dir}) for no-WiFi lab mode.")
            return rec
        except Exception as exc:
            self.get_logger().warn(f"Failed to load offline Vosk model: {exc}")
            return None

    # -----------------------------------------------------------------
    # ROS 2 Callbacks -> Thread-Safe Queue
    # -----------------------------------------------------------------
    def _should_be_connected(self) -> bool:
        return self._mic_active or (time.monotonic() < self._prompt_active_until)

    def _set_ai_state(self, state: str):
        self.ai_state_pub.publish(String(data=state))

    def _on_mic_active(self, msg: Bool):
        active = bool(msg.data)
        self._mic_active = active
        self._last_partial = ""
        if active:
            self._drop_current_ai_turn = False
            self._suppress_ai_audio_until = 0.0
            if self._gemini_configured and not self._quota_limited:
                # Fresh explicit mic toggle resets transient network backoff/cooldown
                self._cooldown_until = 0.0
                self._backoff_sec = 2.0
            if self._gemini_online:
                status = "Mic ON — listening (Gemini Live)"
                self._set_ai_state("listening")
            elif self._gemini_configured and time.monotonic() >= self._cooldown_until:
                status = "Mic ON — connecting Gemini Live..."
                self._set_ai_state("connecting")
            elif self._vosk_recognizer is not None:
                status = "Mic ON — listening (Offline Vosk)"
                self._set_ai_state("offline")
            else:
                status = "Mic ON — offline STT not installed"
                self._set_ai_state("offline")
        else:
            status = "Mic MUTED"
            self._ai_speaking = False
            if self._gemini_online:
                self._enqueue("audio_end", True)
            self._set_ai_state("idle" if self._gemini_configured else "offline")
            if self._vosk_recognizer is not None:
                with self._vosk_lock:
                    self._vosk_recognizer.Reset()
        self.user_transcript_pub.publish(String(data=status))

    def _on_speaker_busy(self, msg: Bool):
        busy = bool(msg.data)
        if busy or self._speaker_busy:
            self._last_speaker_busy_ts = time.monotonic()
        self._speaker_busy = busy

    def _on_audio_in(self, msg: UInt8MultiArray):
        if msg.data:
            if (
                self._ai_speaking
                or self._speaker_busy
                or (time.monotonic() - self._last_speaker_busy_ts) < self._echo_holdoff_sec
            ):
                return
            raw = bytes(msg.data)
            if not self._logged_first_audio_in:
                self._logged_first_audio_in = True
                mode = "Gemini Live" if self._gemini_online else "Offline STT"
                self.get_logger().info(
                    f"Receiving Pi microphone audio (/trainerbot/audio_in) -> {mode}."
                )
            if self._gemini_online:
                self._enqueue("audio", raw)
            elif self._vosk_recognizer is not None:
                self._process_vosk_audio(raw)

    def _process_vosk_audio(self, raw_bytes: bytes):
        try:
            with self._vosk_lock:
                if self._vosk_recognizer.AcceptWaveform(raw_bytes):
                    res = json.loads(self._vosk_recognizer.Result() or "{}")
                    text = res.get("text", "").strip()
                    self._last_partial = ""
                    if text:
                        self._handle_transcript(text, is_offline=True)
                else:
                    partial = json.loads(self._vosk_recognizer.PartialResult() or "{}").get("partial", "").strip()
                    if partial:
                        p_lower = partial.lower()
                        p_tokens = _tokenize(p_lower)
                        now = time.monotonic()
                        partial_cmd = command_from_words(p_tokens)
                        if _matches_stop_word(p_lower, p_tokens) and (now - self._last_offline_stop) > 1.2:
                            self._last_offline_stop = now
                            self._last_partial = ""
                            self._vosk_recognizer.Reset()
                            self._handle_transcript(partial, is_offline=True)
                        elif _matches_wake_word(p_lower, p_tokens) and (now - self._last_wake_chime) > 3.0:
                            self._last_wake_chime = now
                            self.sound_pub.publish(String(data="wake"))
                            self.user_transcript_pub.publish(String(data=f"[WAKE] {partial}"))
                        elif partial_cmd and (partial_cmd != self._last_offline_cmd or (now - self._last_offline_cmd_time) > 1.8):
                            self._last_offline_cmd = partial_cmd
                            self._last_offline_cmd_time = now
                            self._last_partial = ""
                            self._vosk_recognizer.Reset()
                            self._handle_transcript(partial, is_offline=True)
                        elif partial != self._last_partial:
                            self._last_partial = partial
                            self.user_transcript_pub.publish(String(data=f"... {partial}"))
        except Exception as exc:
            self.get_logger().warn(f"Offline Vosk error: {exc}", throttle_duration_sec=5.0)

    def _on_prompt(self, msg: String):
        text = msg.data.strip()
        if text:
            self._drop_current_ai_turn = False
            self._suppress_ai_audio_until = 0.0
            snapshot, _ = self._build_live_context_snapshot()
            if snapshot:
                text = f"{text} [LIVE_WORKOUT_TELEMETRY] {snapshot}"
            with self._state_lock:
                self._force_frame_refresh = True
            now = time.monotonic()
            self._output_tx_buf.clear()
            self._pending_output_tx.clear()
            self._prompt_active_until = now + 35.0
            self._reply_allowed_until = now + 35.0
            self.get_logger().info("Sending dashboard prompt to Gemini Live.")
            self._enqueue("text", text)

    def _on_landmarks(self, msg: String):
        # Cache latest anonymized telemetry and keep a lightweight ring buffer of landmarks
        # for on-demand biomechanical hallmark analysis.
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if isinstance(data, dict):
            now = time.monotonic()
            with self._state_lock:
                self._latest_telemetry = data
                self._latest_telemetry_ts = now
                if (now - self._last_hallmark_sample_ts) >= 0.5:
                    self._hallmark_buffer.append((now, dict(data)))
                    self._last_hallmark_sample_ts = now

    def _on_exercise_preview(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        now = time.monotonic()
        img_b64 = data.get("image")
        has_img = isinstance(img_b64, str) and bool(img_b64)
        ex_id = data.get("exercise_id")
        angle_deg = data.get("angle_degrees")
        meta = {
            "source": "exercise",
            "status": data.get("status"),
            "angle_deg": angle_deg,
            "exercise_id": ex_id,
        }
        first_frame = False
        with self._state_lock:
            self._latest_exercise_preview_ts = now if (has_img or ex_id) else 0.0
            self._latest_preview_meta = meta
            self._latest_preview_meta_ts = now
            if angle_deg is not None and (now - self._last_hallmark_sample_ts) >= 0.5:
                try:
                    self._hallmark_buffer.append((now, {"detected": True, "focus_angle_deg": float(angle_deg)}))
                    self._last_hallmark_sample_ts = now
                except (TypeError, ValueError):
                    pass
            if has_img:
                self._latest_frame_b64 = img_b64
                self._latest_frame_source = "exercise"
                self._latest_frame_ts = now
                self._latest_frame_seq += 1
                if (now - self._last_frame_sample_ts) >= self.frame_sample_sec:
                    self._frame_buffer.append((now, "exercise", img_b64, angle_deg))
                    self._last_frame_sample_ts = now
                if not self._logged_first_frame:
                    self._logged_first_frame = True
                    first_frame = True
        if first_frame:
            self.get_logger().info(
                "Buffered camera frames ready (/trainerbot/exercises/preview)."
            )

    def _on_elbow_preview(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        now = time.monotonic()
        img_b64 = data.get("image")
        has_img = isinstance(img_b64, str) and bool(img_b64)
        angle_deg = data.get("focus_angle_deg")
        meta = {
            "source": "vision",
            "status": data.get("status"),
            "angle_deg": angle_deg,
            "exercise_id": data.get("exercise_id"),
            "follow_active": data.get("follow_active"),
        }
        first_frame = False
        with self._state_lock:
            if (now - self._latest_exercise_preview_ts) < 1.5:
                return
            self._latest_preview_meta = meta
            self._latest_preview_meta_ts = now
            if angle_deg is not None and (now - self._last_hallmark_sample_ts) >= 0.5:
                try:
                    self._hallmark_buffer.append((now, {"detected": True, "focus_angle_deg": float(angle_deg)}))
                    self._last_hallmark_sample_ts = now
                except (TypeError, ValueError):
                    pass
            if has_img:
                self._latest_frame_b64 = img_b64
                self._latest_frame_source = "vision"
                self._latest_frame_ts = now
                self._latest_frame_seq += 1
                if (now - self._last_frame_sample_ts) >= self.frame_sample_sec:
                    self._frame_buffer.append((now, "vision", img_b64, angle_deg))
                    self._last_frame_sample_ts = now
                if not self._logged_first_frame:
                    self._logged_first_frame = True
                    first_frame = True
        if first_frame:
            self.get_logger().info(
                "Buffered camera frames ready (/trainerbot/elbow_preview)."
            )

    def _on_exercise_session(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if isinstance(data, dict):
            with self._state_lock:
                self._latest_session = data

    def _on_audio_interrupt(self, msg: Bool):
        if not msg.data:
            return
        self._pending_audio.clear()
        self._pending_output_tx.clear()
        self._output_tx_buf.clear()
        if self._ai_speaking:
            self._drop_current_ai_turn = True
            self._suppress_ai_audio_until = max(self._suppress_ai_audio_until, time.monotonic() + 1.2)
            self._ai_speaking = False
            self._set_ai_state("interrupted")

    def _trigger_reliable_stop(self, reason: str, transcript: str = "") -> bool:
        """Immediately mute AI audio/text and publish deduplicated stop signals across voice & GUI."""
        now = time.monotonic()
        self._drop_current_ai_turn = True
        self._suppress_ai_audio_until = max(self._suppress_ai_audio_until, now + 2.5)
        self._ai_speaking = False
        self._pending_exercise = None
        self._pending_audio.clear()
        self._pending_output_tx.clear()
        self._output_tx_buf.clear()
        self._reply_allowed_until = 0.0
        if (now - self._last_stop_ts) < 1.2:
            return False
        self._last_stop_ts = now
        self.interrupt_pub.publish(Bool(data=True))
        self.follow_pub.publish(Bool(data=False))
        self.selected_game_pub.publish(String(data="no_game"))
        self.voice_cmd_pub.publish(String(data="stop"))
        suffix = f": {transcript}" if transcript else ""
        self.get_logger().info(f"{reason} RELIABLE STOP triggered{suffix}")
        return True

    def _on_active_exercise(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if isinstance(data, dict):
            with self._state_lock:
                self._active_exercise = data if data.get("id") or data.get("name") else None
            self._pending_exercise = None

    def _on_rep_status(self, msg: String):
        text = msg.data.strip()
        with self._state_lock:
            self._latest_rep_status = text

    def _on_coach_warning(self, msg: String):
        text = msg.data.strip()
        with self._state_lock:
            self._latest_coach_warning = text

    def _sample_buffered_frames(
        self, max_frames: int | None = None, max_age_s: float = 15.0
    ) -> list[tuple[str, bytes]]:
        """Decode up to `max_frames` evenly-spaced recent frames from the local buffer."""
        limit = max(1, min(4, int(max_frames or self.max_analysis_frames)))
        now = time.monotonic()
        with self._state_lock:
            fresh = [
                (src, b64)
                for ts, src, b64, _ in self._frame_buffer
                if (now - ts) <= max_age_s and b64
            ]
            if not fresh and self._latest_frame_b64 and (now - self._latest_frame_ts) <= max_age_s:
                fresh = [(self._latest_frame_source or "camera", self._latest_frame_b64)]
        if not fresh:
            return []
        if len(fresh) > limit:
            if limit == 1:
                chosen = [fresh[-1]]
            else:
                indices = sorted({round(i * (len(fresh) - 1) / (limit - 1)) for i in range(limit)})
                chosen = [fresh[idx] for idx in indices]
        else:
            chosen = fresh
        decoded: list[tuple[str, bytes]] = []
        for src, b64 in chosen:
            try:
                raw = base64.b64decode(b64)
            except Exception:
                continue
            if raw:
                decoded.append((src, raw))
        return decoded

    def _build_live_context_snapshot(self) -> tuple[str | None, tuple]:
        now = time.monotonic()
        with self._state_lock:
            active_exercise = dict(self._active_exercise) if self._active_exercise else None
            preview_meta = dict(self._latest_preview_meta) if self._latest_preview_meta else None
            preview_age_s = (now - self._latest_preview_meta_ts) if self._latest_preview_meta_ts else None
            session = dict(self._latest_session) if self._latest_session else None
            rep_status = self._latest_rep_status
            coach_warning = self._latest_coach_warning
            telemetry = dict(self._latest_telemetry) if self._latest_telemetry else None
            telemetry_age_s = (now - self._latest_telemetry_ts) if self._latest_telemetry_ts else None
            hallmark_history = [
                dict(item) for ts, item in self._hallmark_buffer if (now - ts) <= 15.0
            ]
        return build_live_workout_context(
            active_exercise=active_exercise,
            preview_meta=preview_meta,
            preview_age_s=preview_age_s,
            session=session,
            rep_status=rep_status,
            coach_warning=coach_warning,
            telemetry=telemetry,
            telemetry_age_s=telemetry_age_s,
            hallmark_history=hallmark_history or None,
        )

    def _enqueue(self, kind: str, payload: object):
        try:
            self._outbound_queue.put_nowait((kind, payload))
        except queue.Full:
            pass

    # -----------------------------------------------------------------
    # Asyncio Live Session Lifecycle
    # -----------------------------------------------------------------
    def _run_async_loop(self):
        asyncio.run(self._session_manager())

    def _build_tool_declarations(self):
        return [
            types.FunctionDeclaration(
                name="start_exercise",
                description="Start a TrainerBot rehabilitation exercise on the robot and dashboard GUI.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "exercise_id": {
                            "type": "STRING",
                            "enum": list(_VALID_EXERCISES),
                            "description": "Exercise ID to start on the robot and dashboard.",
                        }
                    },
                    "required": ["exercise_id"],
                },
            ),
            types.FunctionDeclaration(
                name="stop_exercise",
                description="Stop or finish the active exercise and pause robot movement.",
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="set_auto_framing",
                description="Enable or pause autonomous TurtleBot person framing.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "enabled": {
                            "type": "BOOLEAN",
                            "description": "True to start auto-framing, False to pause.",
                        }
                    },
                    "required": ["enabled"],
                },
            ),
            types.FunctionDeclaration(
                name="analyze_workout_buffer",
                description=(
                    "Fetch recent buffered camera frames, posture hallmarks, and repetition stats "
                    "when the user asks about form, posture, camera view, or reps."
                ),
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "include_frames": {
                            "type": "BOOLEAN",
                            "description": "Whether to attach recent buffered camera frames.",
                        }
                    },
                },
            ),
        ]

    def _build_live_config(self):
        cfg_kwargs = {
            "response_modalities": [types.Modality.AUDIO],
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "system_instruction": types.Content(parts=[types.Part(text=SYSTEM_INSTRUCTION)]),
        }
        if hasattr(types, "SpeechConfig"):
            speech_kwargs = {}
            if hasattr(types, "VoiceConfig") and hasattr(types, "PrebuiltVoiceConfig") and self.voice_name:
                speech_kwargs["voice_config"] = types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice_name)
                )
            if self._use_language_code and self.language_code:
                speech_kwargs["language_code"] = self.language_code
            if speech_kwargs:
                cfg_kwargs["speech_config"] = types.SpeechConfig(**speech_kwargs)
        if self._tools_supported and hasattr(types, "Tool") and hasattr(types, "FunctionDeclaration"):
            cfg_kwargs["tools"] = [types.Tool(function_declarations=self._build_tool_declarations())]
        if hasattr(types, "SessionResumptionConfig"):
            cfg_kwargs["session_resumption"] = types.SessionResumptionConfig(
                handle=self._resumption_handle
            )
        if hasattr(types, "ContextWindowCompressionConfig") and hasattr(types, "SlidingWindow"):
            cfg_kwargs["context_window_compression"] = types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            )
        return types.LiveConnectConfig(**cfg_kwargs)

    async def _session_manager(self):
        client = genai.Client(api_key=self.api_key, http_options={"api_version": "v1beta"})

        while not self._stop_event.is_set():
            if not self._should_be_connected():
                await asyncio.sleep(0.3)
                continue

            now = time.monotonic()
            if now < self._cooldown_until:
                self._gemini_online = False
                await asyncio.sleep(1.0)
                continue

            while self._connect_timestamps and (now - self._connect_timestamps[0]) > 300.0:
                self._connect_timestamps.popleft()
            if len(self._connect_timestamps) >= 6:
                self._cooldown_until = now + 60.0
                self._gemini_online = False
                self._ai_speaking = False
                self.gemini_online_pub.publish(Bool(data=False))
                self._set_ai_state("offline")
                self.get_logger().warn(
                    "Gemini reconnect limit reached (6 attempts / 5 min) — 60s quota cooldown, using Offline Vosk."
                )
                self.user_transcript_pub.publish(
                    String(data="Gemini reconnect limit reached (60s cooldown) — Offline Vosk active")
                )
                await asyncio.sleep(1.0)
                continue

            self._connect_timestamps.append(now)
            connect_started = now
            try:
                config = self._build_live_config()
                async with client.aio.live.connect(model=self.model, config=config) as session:
                    self._gemini_online = True
                    self._quota_limited = False
                    self.gemini_online_pub.publish(Bool(data=True))
                    self._set_ai_state("listening" if self._mic_active else "idle")
                    self.get_logger().info(
                        f"Connected to Gemini Live session ({self.model}, resumed={self._resumption_handle is not None})."
                    )
                    if self._mic_active:
                        self.user_transcript_pub.publish(
                            String(data="Mic ON — listening (Gemini Live)")
                        )
                    send_lock = asyncio.Lock()
                    sender = asyncio.create_task(self._send_loop(session, send_lock))
                    receiver = asyncio.create_task(self._receive_loop(session, send_lock))
                    done, pending = await asyncio.wait(
                        [sender, receiver], return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    for task in done:
                        exc = task.exception()
                        if exc is not None:
                            raise exc
                    if (time.monotonic() - connect_started) >= 10.0:
                        self._backoff_sec = 2.0
            except Exception as exc:
                err_lower = str(exc).lower()
                quick_fail = (time.monotonic() - connect_started) < 5.0
                if any(tok in err_lower for tok in ("429", "quota", "resource_exhausted", "rate")):
                    self._quota_limited = True
                    self._cooldown_until = time.monotonic() + 60.0
                    self.gemini_online_pub.publish(Bool(data=False))
                    self._set_ai_state("offline")
                    self.get_logger().warn(f"Gemini quota/rate limit — 60s cooldown: {exc}")
                    self.user_transcript_pub.publish(
                        String(data="Gemini quota cooldown (60s) — using Offline Vosk")
                    )
                elif quick_fail and self._use_language_code:
                    self._use_language_code = False
                    self.get_logger().warn(
                        f"Gemini connect failed quickly ({exc}); retrying without language_code override."
                    )
                elif quick_fail and self._tools_supported:
                    self._tools_supported = False
                    self.get_logger().warn(
                        f"Gemini connect failed quickly ({exc}); retrying without function declarations."
                    )
                else:
                    self.gemini_online_pub.publish(Bool(data=False))
                    self._set_ai_state("offline")
                    self.get_logger().warn(
                        f"Gemini Live disconnected (retrying in {self._backoff_sec:.0f}s): {exc}"
                    )
                    slept = 0.0
                    while slept < self._backoff_sec and not self._stop_event.is_set() and self._should_be_connected():
                        await asyncio.sleep(0.5)
                        slept += 0.5
                    self._backoff_sec = min(30.0, self._backoff_sec * 2.0)
            finally:
                self._ai_speaking = False
                if self._gemini_online:
                    self._gemini_online = False
                    if (time.monotonic() - connect_started) >= 10.0:
                        self._backoff_sec = 2.0
                    if not self._should_be_connected():
                        self.gemini_online_pub.publish(Bool(data=True))
                        self._set_ai_state("idle")

    async def _send_buffered_frames_locked(self, session, max_frames: int | None = None) -> int:
        """Send evenly sampled frames from the local ring buffer under `send_lock`."""
        if not self.enable_video:
            return 0
        frames = self._sample_buffered_frames(max_frames=max_frames)
        sent = 0
        for _src, jpeg_bytes in frames:
            await session.send_realtime_input(
                video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
            )
            sent += 1
        if sent:
            self._last_burst_sent_ts = time.monotonic()
            if not self._logged_first_video_sent:
                self._logged_first_video_sent = True
                self.get_logger().info(
                    f"Sent {sent} buffered annotated camera frame(s) to Gemini Live on demand."
                )
        return sent

    async def _send_loop(self, session, send_lock):
        loop = asyncio.get_running_loop()
        while not self._stop_event.is_set() and self._should_be_connected():
            try:
                kind, payload = await loop.run_in_executor(
                    None, lambda: self._outbound_queue.get(timeout=0.2)
                )
            except queue.Empty:
                continue

            async with send_lock:
                if kind == "audio":
                    await session.send_realtime_input(
                        audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000")
                    )
                elif kind == "analysis_burst":
                    now = time.monotonic()
                    if (now - self._last_burst_sent_ts) > 4.0:
                        await self._send_buffered_frames_locked(
                            session, max_frames=self.max_analysis_frames
                        )
                    include_tel = isinstance(payload, dict) and payload.get("include_telemetry", True)
                    if include_tel and self._client_content_supported:
                        snapshot, _ = self._build_live_context_snapshot()
                        if snapshot:
                            try:
                                await session.send_client_content(
                                    turns=types.Content(
                                        role="user",
                                        parts=[types.Part(text=f"[LIVE_WORKOUT_TELEMETRY] {snapshot}")],
                                    ),
                                    turn_complete=False,
                                )
                            except Exception as exc:
                                self._client_content_supported = False
                                self.get_logger().warn(
                                    f"Disabling silent send_client_content telemetry ({exc})."
                                )
                elif kind == "text":
                    text = str(payload)
                    lower = text.lower()
                    with self._state_lock:
                        force_refresh = self._force_frame_refresh
                        self._force_frame_refresh = False
                    if force_refresh or "more details" in lower or any(
                        tok in lower for tok in ("form", "posture", "camera", "hallmark", "reps")
                    ):
                        await self._send_buffered_frames_locked(session, max_frames=3)
                    await session.send_realtime_input(text=text)
                elif kind == "audio_end":
                    await session.send_realtime_input(audio_stream_end=True)

    async def _handle_tool_call(self, session, send_lock, tool_call):
        calls = getattr(tool_call, "function_calls", None) or []
        if not calls:
            return
        responses = []
        for call in calls:
            name = getattr(call, "name", "")
            args = getattr(call, "args", None) or {}
            call_id = getattr(call, "id", None)
            resp: dict[str, object]
            if name == "start_exercise":
                exercise_id = str(args.get("exercise_id", "")).strip().lower()
                if exercise_id in _VALID_EXERCISE_SET:
                    self._pending_exercise = None
                    self.selected_game_pub.publish(String(data=exercise_id))
                    self.get_logger().info(
                        f"Gemini tool start_exercise -> /trainerbot/selected_game: {exercise_id}"
                    )
                    resp = {"started": True, "exercise_id": exercise_id}
                else:
                    resp = {"started": False, "error": f"Unknown exercise_id: {exercise_id}"}
            elif name == "stop_exercise":
                self._trigger_reliable_stop("Gemini tool stop_exercise")
                resp = {"stopped": True}
            elif name == "set_auto_framing":
                enabled = bool(args.get("enabled", True))
                cmd = "start_follower" if enabled else "stop_follower"
                self.selected_game_pub.publish(String(data=cmd))
                self.get_logger().info(
                    f"Gemini tool set_auto_framing -> /trainerbot/selected_game: {cmd}"
                )
                resp = {"auto_framing_enabled": enabled}
            elif name == "analyze_workout_buffer":
                include_frames = bool(args.get("include_frames", True))
                sent_count = 0
                if include_frames and (time.monotonic() - self._last_burst_sent_ts) > 2.0:
                    async with send_lock:
                        sent_count = await self._send_buffered_frames_locked(
                            session, max_frames=self.max_analysis_frames
                        )
                    if sent_count > 0:
                        await asyncio.sleep(0.15)
                snapshot, _ = self._build_live_context_snapshot()
                telemetry_obj = (
                    json.loads(snapshot)
                    if snapshot
                    else {"status": "No recent workout data yet"}
                )
                resp = {
                    "frames_sent": sent_count,
                    "telemetry": telemetry_obj,
                    "coaching_note": (
                        "Evaluate both the attached camera frames and detected_form_issues honestly; "
                        "point out any measured or visible posture faults directly."
                    ),
                }
            else:
                resp = {"error": f"Unknown tool: {name}"}

            responses.append(
                types.FunctionResponse(id=call_id, name=name, response=resp)
            )

        if responses:
            async with send_lock:
                await session.send_tool_response(function_responses=responses)

    async def _receive_loop(self, session, send_lock):
        # CRITICAL: google-genai's session.receive() stops iterating after each turn_complete;
        # loop continuously so the WebSocket stays open across all conversation turns!
        while not self._stop_event.is_set() and self._should_be_connected():
            received_any = False
            async for response in session.receive():
                received_any = True
                if self._stop_event.is_set():
                    return

                res_update = getattr(response, "session_resumption_update", None)
                if res_update and getattr(res_update, "resumable", False) and getattr(res_update, "new_handle", None):
                    self._resumption_handle = str(res_update.new_handle)

                go_away = getattr(response, "go_away", None)
                if go_away is not None:
                    self.get_logger().info("Gemini GoAway received — reconnecting seamlessly with session handle.")
                    return

                tool_call = getattr(response, "tool_call", None)
                if tool_call is not None:
                    await self._handle_tool_call(session, send_lock, tool_call)

                content = getattr(response, "server_content", None)
                if not content:
                    continue

                if getattr(content, "interrupted", False) is True:
                    self._ai_speaking = False
                    self._pending_audio.clear()
                    self._pending_output_tx.clear()
                    self._output_tx_buf.clear()
                    self.interrupt_pub.publish(Bool(data=True))
                    self._set_ai_state("interrupted")
                    self.user_transcript_pub.publish(String(data="Interrupted — listening..."))

                in_tx = getattr(content, "input_transcription", None)
                if in_tx and getattr(in_tx, "text", None) and in_tx.text.strip():
                    now = time.monotonic()
                    if (now - self._last_input_tx_time) > 2.5:
                        self._input_tx_buf.clear()
                        self._stop_fired_this_turn = False
                        self._wake_fired_this_turn = False
                        self._cmd_fired_this_turn = None
                    self._last_input_tx_time = now
                    self._input_tx_buf.append(str(in_tx.text))
                    joined_in = _join_tx_chunks(self._input_tx_buf)
                    in_lower = joined_in.lower()
                    in_tokens = _tokenize(in_lower)
                    if (
                        not self._stop_fired_this_turn
                        and not _matches_stop_word(in_lower, in_tokens)
                        and not is_stop_phrase(in_tokens)
                        and (now - self._last_stop_ts) > 1.2
                    ):
                        self._drop_current_ai_turn = False
                    self._handle_transcript(
                        joined_in,
                        is_offline=False,
                        streaming=True,
                    )

                now_media = time.monotonic()
                if self._drop_current_ai_turn and now_media >= self._suppress_ai_audio_until:
                    self._drop_current_ai_turn = False
                suppressed = self._drop_current_ai_turn or (now_media < self._suppress_ai_audio_until)
                reply_allowed = (not suppressed) and (
                    self._mic_active or (now_media <= self._reply_allowed_until)
                )

                # Process ALL parts in model_turn (audio + optional text)
                model_turn = getattr(content, "model_turn", None)
                if not suppressed and model_turn and getattr(model_turn, "parts", None):
                    for part in model_turn.parts:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            if reply_allowed:
                                if not self._ai_speaking:
                                    self._ai_speaking = True
                                    self._set_ai_state("speaking")
                                out_msg = UInt8MultiArray()
                                out_msg.data = list(inline.data)
                                self.audio_out_pub.publish(out_msg)
                            elif len(self._pending_audio) < 30:
                                self._pending_audio.append(bytes(inline.data))

                out_tx = getattr(content, "output_transcription", None)
                if not suppressed and out_tx and getattr(out_tx, "text", None) and out_tx.text.strip():
                    raw_out = str(out_tx.text)
                    if reply_allowed:
                        if not self._ai_speaking:
                            self._ai_speaking = True
                            self._set_ai_state("speaking")
                        if self._pending_output_tx:
                            self._output_tx_buf.extend(self._pending_output_tx)
                            self._pending_output_tx.clear()
                        self._output_tx_buf.append(raw_out)
                        joined_reply = _join_tx_chunks(self._output_tx_buf)
                        if joined_reply:
                            now_tx = time.monotonic()
                            if (now_tx - self._last_coach_pub_ts) >= 0.25:
                                self._last_coach_pub_ts = now_tx
                                self.coach_msg_pub.publish(String(data=joined_reply))
                            with self._state_lock:
                                idle_now = self._active_exercise is None
                            reply_lower = joined_reply.lower()
                            if (
                                idle_now
                                and (now_tx - self._last_stop_ts) > 5.0
                                and any(
                                    cue in reply_lower
                                    for cue in ("start", "confirm", "try", "ready", "would you", "want to", "like to")
                                )
                            ):
                                proposed = mentioned_exercise(_tokenize(reply_lower))
                                if proposed:
                                    self._pending_exercise = proposed
                    elif len(self._pending_output_tx) < 40:
                        self._pending_output_tx.append(raw_out)

                if getattr(content, "turn_complete", False) is True:
                    final_reply = _join_tx_chunks(self._output_tx_buf)
                    if final_reply and not suppressed:
                        self._last_coach_pub_ts = time.monotonic()
                        self.coach_msg_pub.publish(String(data=final_reply))
                    self._ai_speaking = False
                    self._drop_current_ai_turn = False
                    self._pending_audio.clear()
                    self._pending_output_tx.clear()
                    self._output_tx_buf.clear()
                    self._input_tx_buf.clear()
                    self._stop_fired_this_turn = False
                    self._wake_fired_this_turn = False
                    self._cmd_fired_this_turn = None
                    self._set_ai_state("listening" if self._mic_active else "idle")
            if not received_any:
                # Server closed stream cleanly
                return

    def _handle_transcript(self, transcript: str, is_offline: bool = False, streaming: bool = False):
        if not transcript:
            return
        prefix = "Offline voice" if is_offline else "User voice"
        if not streaming:
            self.get_logger().info(f"{prefix} transcript: {transcript}")
        lower_tx = transcript.lower()
        tokens = _tokenize(lower_tx)

        if _matches_stop_word(lower_tx, tokens) or is_stop_phrase(tokens):
            # Priority 1: immediate stop before any wake/reply handling
            if not (streaming and self._stop_fired_this_turn):
                if streaming:
                    self._stop_fired_this_turn = True
                if is_offline:
                    self._last_offline_stop = time.monotonic()
                self._trigger_reliable_stop(prefix, transcript)
            self.user_transcript_pub.publish(String(data=f"[STOP] {transcript}"))
            return

        if _matches_wake_word(lower_tx, tokens) or any(w in tokens for w in ("pain", "help")):
            # Priority 2: wake word or pain/help
            now = time.monotonic()
            if not (streaming and self._wake_fired_this_turn):
                if streaming:
                    self._wake_fired_this_turn = True
                self.get_logger().info(f"{prefix} transcript: {transcript}")
                if (now - self._last_wake_chime) > 3.0:
                    self._last_wake_chime = now
                    self.sound_pub.publish(String(data="wake"))
            if not is_offline:
                self._reply_allowed_until = now + 25.0
                for buffered in self._pending_audio:
                    out_msg = UInt8MultiArray()
                    out_msg.data = list(buffered)
                    self.audio_out_pub.publish(out_msg)
                self._pending_audio.clear()
                if self._pending_output_tx:
                    self._output_tx_buf.extend(self._pending_output_tx)
                    self._pending_output_tx.clear()
                    joined_reply = _join_tx_chunks(self._output_tx_buf)
                    if joined_reply:
                        self.coach_msg_pub.publish(String(data=joined_reply))
            self.user_transcript_pub.publish(String(data=f"[WAKE] {transcript}"))
            matched = self._detect_voice_commands(
                lower_tx, tokens, streaming=streaming, is_offline=is_offline
            )
            if is_offline and not matched:
                if any(w in tokens for w in ("pain", "hurt", "ache", "back")):
                    prompt_msg = (
                        "Please stop and rest right away if you feel pain. "
                        "I am offline right now so I cannot give open medical Q&A; consult a clinician if pain persists."
                    )
                else:
                    prompt_msg = (
                        "Offline mode: I cannot answer open questions without internet. "
                        "Say start pull-ups, dips, forward lean, details, routine, or stop."
                    )
                self.coach_msg_pub.publish(String(data=prompt_msg))
                self.tts_pub.publish(String(data=prompt_msg))
            return

        now = time.monotonic()
        if not streaming or (now - self._last_user_tx_pub_ts) >= 0.25:
            self._last_user_tx_pub_ts = now
            self.user_transcript_pub.publish(String(data=transcript))
        matched = self._detect_voice_commands(
            lower_tx, tokens, streaming=streaming, is_offline=is_offline
        )
        if is_offline and not streaming and not matched and len(tokens) >= 3:
            if any(w in tokens for w in ("pain", "hurt", "ache", "back", "sore")):
                offline_reply = (
                    "Please stop and rest immediately if you feel pain. "
                    "There is no internet connection right now for open AI advice."
                )
            else:
                offline_reply = (
                    "No internet connection is available for open AI questions like calories or general fitness. "
                    "Offline mode still supports exercise commands, form details, routine suggestions, and stop."
                )
            self.coach_msg_pub.publish(String(data=offline_reply))
            self.tts_pub.publish(String(data=offline_reply))

    def _detect_voice_commands(
        self,
        lower_text: str,
        tokens: list[str],
        streaming: bool = False,
        is_offline: bool = False,
    ) -> str | None:
        if _matches_stop_word(lower_text, tokens) or is_stop_phrase(tokens):
            cmd = "stop"
        elif not is_offline:
            explicit_start = any(w in tokens for w in ("start", "begin", "launch"))
            if self._pending_exercise and (
                is_confirmation(tokens)
                or (explicit_start and not mentioned_exercise(tokens))
            ):
                cmd = self._pending_exercise
                self._pending_exercise = None
            else:
                raw_cmd = command_from_words(tokens)
                mentioned = mentioned_exercise(tokens)
                if raw_cmd == "stop":
                    cmd = "stop"
                elif raw_cmd in ("more_details", "suggest_routine"):
                    # Gemini Live already hears the spoken question directly; avoid bouncing
                    # duplicate prompts back via rehab_coach_node -> /trainerbot/gemini_prompt.
                    cmd = None
                elif mentioned and not explicit_start:
                    # Wait for Gemini to state benefits + user confirmation before launching
                    self._pending_exercise = mentioned
                    cmd = None
                elif explicit_start and mentioned:
                    self._pending_exercise = None
                    cmd = mentioned
                elif raw_cmd == "start" and self._active_exercise is None:
                    cmd = None
                else:
                    cmd = raw_cmd
        else:
            cmd = command_from_words(tokens)

        if cmd == "stop":
            if streaming and cmd == self._cmd_fired_this_turn:
                return cmd
            if streaming:
                self._cmd_fired_this_turn = cmd
            self._trigger_reliable_stop("Voice command", lower_text)
            return cmd

        if cmd:
            if streaming and cmd == self._cmd_fired_this_turn:
                return cmd
            if streaming:
                self._cmd_fired_this_turn = cmd
            self.get_logger().info(f"Voice command detected -> /trainerbot/voice_command: {cmd}")
            self.voice_cmd_pub.publish(String(data=cmd))
        return cmd

    def destroy_node(self):
        self._stop_event.set()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = GeminiLiveNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
