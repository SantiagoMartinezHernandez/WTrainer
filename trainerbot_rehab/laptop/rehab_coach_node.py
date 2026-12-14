#!/usr/bin/env python3
"""Rehabilitation-first Game Loop & Coach Orchestrator (Laptop Brain).

Manages the exercise catalog, evaluates form and safety warnings ahead of rep
counts, reacts to Node-RED GUI selections and voice commands, triggers the
startup victory chime once the robot is ready, and forwards complex Q&A or
routine suggestions (using only anonymized metrics) to Gemini Live API.
"""

import collections
import json
import os
import signal
import statistics
import time
from uuid import uuid4

import rclpy
from ament_index_python.packages import get_package_share_directory
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from std_msgs.msg import Bool, String

# The exercise app scores and reports these three modes. Only the side-view
# forward lean uses a fixed side-on camera to measure the angle at the hip.
PAGE_ONE_EXERCISES = {"pull_up": "Pull-ups", "dip": "Dips", "core_reach": "Seated Forward Lean"}


def _load_catalog() -> dict[str, dict]:
    candidates = []
    try:
        share_dir = get_package_share_directory("trainerbot_rehab")
        candidates.append(os.path.join(share_dir, "config", "exercise_catalog.json"))
    except Exception:
        pass

    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.normpath(os.path.join(here, "..", "..", "config", "exercise_catalog.json")))

    for path in candidates:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {ex["id"]: ex for ex in data.get("exercises", [])}
    return {}


class RehabCoachNode(Node):
    """Safety-first rehabilitation state machine and coach coordinator."""

    def __init__(self):
        super().__init__("rehab_coach_node")

        self.catalog = _load_catalog()
        for exercise_id, name in PAGE_ONE_EXERCISES.items():
            self.catalog[exercise_id] = {
                "id": exercise_id, "name": name, "focus_joints": [11, 13, 15],
                "framing_distance_m": 1.40,  # Same camera distance as the guided elbow exercises.
                "goal": f"Record a rep when one visible elbow straightens, bends and straightens again during {name.lower()}.",
                "cues": {"start": f"{name} started. Keep one arm in view from shoulder to wrist."},
            }
        self.catalog["core_reach"].update(
            focus_joints=[11, 23, 25],
            goal="Measure the angle at the hip during a seated forward lean and return.",
            cues={"start": "Seated Forward Lean started. Sit sideways with your shoulder, hip and knee in view."},
        )
        self.alias_map = {
            ex["legacy_alias"]: ex_id
            for ex_id, ex in self.catalog.items()
            if "legacy_alias" in ex
        }

        # State
        self.active_exercise: dict | None = None
        self.active_session_id = None
        self.rep_count = 0
        self.rep_phase = "REST"  # REST -> FLEXED -> REST
        self.rep_start_time = 0.0
        self.last_warning_time = 0.0
        self.latest_summary: dict = {"detected": False}
        self._startup_announced = False
        self.gemini_online = False
        self.mic_active = False
        self._angle_window = collections.deque(maxlen=5)
        self._violation_since: dict[str, float] = {}
        self._last_stop_announce_ts = -10.0

        # Publishers
        retained_state = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.active_ex_pub = self.create_publisher(String, "/trainerbot/active_exercise", retained_state)
        self.follow_pub = self.create_publisher(Bool, "/trainerbot/follow_enable", 10)
        self.sound_pub = self.create_publisher(String, "/trainerbot/play_sound", 10)
        self.tts_pub = self.create_publisher(String, "/trainerbot/tts_text", 10)
        self.interrupt_pub = self.create_publisher(Bool, "/trainerbot/audio_interrupt", 10)
        self.coach_msg_pub = self.create_publisher(String, "/trainerbot/coach_message", 10)
        self.warning_pub = self.create_publisher(String, "/trainerbot/coach_warning", 10)
        self.rep_status_pub = self.create_publisher(String, "/trainerbot/rep_status", 10)
        self.gemini_prompt_pub = self.create_publisher(String, "/trainerbot/gemini_prompt", 10)

        # Subscriptions
        online_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(String, "/trainerbot/selected_game", self._on_selected_game, 10)
        self.create_subscription(String, "/trainerbot/load_exercise", self._on_load_exercise, 10)
        self.create_subscription(String, "/trainerbot/anonymized_landmarks", self._on_landmarks, 10)
        self.create_subscription(String, "/trainerbot/voice_command", self._on_voice_command, 10)
        self.create_subscription(Bool, "/trainerbot/robot_ready", self._on_robot_ready, 10)
        self.create_subscription(Bool, "/trainerbot/gemini_online", self._on_gemini_online, online_qos)
        self.create_subscription(Bool, "/trainerbot/mic_active", self._on_mic_active, 10)
        self.active_ex_pub.publish(String(data="{}"))

        # Startup fallback timer so Node-RED and Pi servo self-test finish before welcome text
        self._welcome_timer = self.create_timer(10.0, self._startup_fallback_timer)
        self.get_logger().info(f"rehab_coach_node ready with {len(self.catalog)} catalog exercises.")

    # -----------------------------------------------------------------
    # Startup Readiness & Victory Sound
    # -----------------------------------------------------------------
    def _on_gemini_online(self, msg: Bool):
        self.gemini_online = bool(msg.data)

    def _on_mic_active(self, msg: Bool):
        self.mic_active = bool(msg.data)

    def _on_robot_ready(self, msg: Bool):
        if msg.data and not self._startup_announced:
            self._announce_ready()

    def _startup_fallback_timer(self):
        self._welcome_timer.cancel()
        if not self._startup_announced:
            self._speak_and_display("Exercise coach is running. Waiting for the robot controller.")

    def _announce_ready(self):
        self._startup_announced = True
        self.sound_pub.publish(String(data="victory"))
        welcome = "The robot controller reports ready. Choose an exercise or ask me to suggest a routine."
        self._speak_and_display(welcome, use_local_tts=True)

    # -----------------------------------------------------------------
    # GUI & Voice Selection Handlers
    # -----------------------------------------------------------------
    @property
    def stationary_exercise(self):
        return (self.active_exercise or {}).get("id") == "core_reach"

    def _on_selected_game(self, msg: String):
        cmd = msg.data.strip()
        if not cmd:
            return
        self.get_logger().info(f"GUI command received on /trainerbot/selected_game: {cmd}")

        if cmd in ("no_game", "stop", "stop_game"):
            self._stop_exercise("Exercise stopped. Take a breather whenever you need.")
            return
        if cmd == "start_follower":
            if self.stationary_exercise:
                self._speak_and_display("End the stationary exercise before starting the follower.")
                return
            self.follow_pub.publish(Bool(data=True))
            self._speak_and_display("Auto-framing requested.", use_local_tts=True)
            return
        if cmd == "stop_follower":
            self.follow_pub.publish(Bool(data=False))
            self._speak_and_display("Auto-framing follower paused.", use_local_tts=True)
            return
        if cmd == "suggest_routine":
            self._ask_gemini_routine_suggestion()
            return
        if cmd == "more_details":
            self._ask_gemini_more_details()
            return

        # Resolve catalog ID or legacy alias (e.g. "elbow_game")
        ex_id = self.alias_map.get(cmd, cmd)
        if ex_id in self.catalog:
            self._start_exercise(self.catalog[ex_id])
        else:
            # Unrecognized query/command -> forward safely to Gemini Live API
            self._forward_to_gemini(cmd)

    def _on_load_exercise(self, msg: String):
        """Load a custom JSON exercise definition directly from Node-RED."""
        try:
            custom_ex = json.loads(msg.data)
            if "focus_joints" in custom_ex and "name" in custom_ex:
                self._start_exercise(custom_ex)
        except Exception as exc:
            self.get_logger().warn(f"Failed to parse custom exercise JSON: {exc}")

    def _on_voice_command(self, msg: String):
        cmd = msg.data.strip().lower()
        self.get_logger().info(f"Voice command received: {cmd}")
        if cmd == "stop":
            self._stop_exercise("Exercise stopped.")
        elif cmd == "start":
            if self.active_exercise is None and self.catalog:
                first_ex = next(iter(self.catalog.values()))
                self._start_exercise(first_ex)
            elif not self.stationary_exercise:
                self.follow_pub.publish(Bool(data=True))
        elif cmd == "more_details":
            self._ask_gemini_more_details()
        elif cmd == "suggest_routine":
            self._ask_gemini_routine_suggestion()
        elif cmd == "basic_info":
            self._give_local_basic_info()
        elif cmd in self.catalog:
            self._start_exercise(self.catalog[cmd])

    # -----------------------------------------------------------------
    # Exercise Lifecycle
    # -----------------------------------------------------------------
    def _start_exercise(self, exercise: dict):
        exercise_id = exercise.get("id") or "custom"
        if self.active_exercise == exercise:
            return  # Repeating a button or voice command keeps the same session.
        self.active_exercise = exercise
        self.active_session_id = str(uuid4())
        self.latest_summary = {"detected": False}
        stationary = self.stationary_exercise
        self.rep_count = 0
        self.rep_phase = "REST"
        self._angle_window.clear()
        self._violation_since.clear()

        # The same selection controls the camera overlay, motion mode and report.
        self.active_ex_pub.publish(String(data=json.dumps({
            "id": exercise_id,
            "session_id": self.active_session_id,
            "stationary": stationary,
            "name": exercise.get("name", "Exercise"),
            "focus_joints": exercise.get("focus_joints", [11, 13, 15]),
            "framing_distance_m": exercise.get("framing_distance_m", 1.05),
            "framing_tilt_offset_deg": exercise.get("framing_tilt_offset_deg", 0.0),
        })))
        self.follow_pub.publish(Bool(data=not stationary))
        if exercise_id in PAGE_ONE_EXERCISES:
            self.rep_status_pub.publish(String(data="No guided exercise in progress"))
        else:
            target_reps = exercise.get("target_reps", 5)
            self.rep_status_pub.publish(String(data=f"0 / {target_reps} reps"))
        self.warning_pub.publish(String(data="Ready" if exercise_id in PAGE_ONE_EXERCISES else "Form check: Ready"))

        start_cue = exercise.get("cues", {}).get(
            "start", f"Starting {exercise.get('name', 'exercise')}. Move slowly and comfortably."
        )
        self._speak_and_display(start_cue, use_local_tts=True)

    def _finish_session(self, end_reason=None):
        self.active_exercise = None
        self.active_session_id = None
        selection = {"end_reason": end_reason} if end_reason else {}
        self.active_ex_pub.publish(String(data=json.dumps(selection)))

    def _stop_exercise(self, message: str):
        self._finish_session()
        self.rep_phase = "REST"
        self.follow_pub.publish(Bool(data=False))
        self.rep_status_pub.publish(String(data="Stopped"))
        self.warning_pub.publish(String(data="Stopped by user"))
        now = time.monotonic()
        if (now - self._last_stop_announce_ts) > 1.5:
            self._last_stop_announce_ts = now
            self.interrupt_pub.publish(Bool(data=True))
            self.sound_pub.publish(String(data="stop"))
            self._speak_and_display(message, use_local_tts=True)

    # -----------------------------------------------------------------
    # Rehab-First Biomechanical Constraints & Rep Loop
    # -----------------------------------------------------------------
    def _update_persistence(self, key: str, violated: bool, now: float, persist_s: float) -> bool:
        """Return True only once a biomechanical violation persists for `persist_s` seconds."""
        if not violated:
            self._violation_since.pop(key, None)
            return False
        since = self._violation_since.setdefault(key, now)
        return (now - since) >= persist_s

    def _check_biomechanics(self, summary: dict, now: float) -> str | None:
        warnings_cfg = self.active_exercise.get("safety_warnings", {})
        persist_s = float(warnings_cfg.get("violation_persist_s", 0.7))
        arm = str(warnings_cfg.get("check_arm", "left")).lower()

        max_tilt = float(warnings_cfg.get("max_torso_tilt_deg", 20.0))
        torso_tilt = abs(float(summary.get("torso_tilt_deg", 0.0)))
        if self._update_persistence("torso_tilt", torso_tilt > max_tilt, now, persist_s):
            return warnings_cfg.get("tilt_warning", "Please keep your torso upright and level.")

        if "max_spine_lean_deg" in warnings_cfg and summary.get("hip_visible") and summary.get("spine_lean_deg") is not None:
            lean_bad = abs(float(summary["spine_lean_deg"])) > float(warnings_cfg["max_spine_lean_deg"])
            if self._update_persistence("spine_lean", lean_bad, now, persist_s):
                return warnings_cfg.get("spine_lean_warning", "Keep your lean smaller to stay safely balanced in your seat.")

        if "max_elbow_flare_deg" in warnings_cfg:
            flare_deg = summary.get(f"{arm}_elbow_flare_deg")
            flare_bad = flare_deg is not None and float(flare_deg) > float(warnings_cfg["max_elbow_flare_deg"])
            if self._update_persistence("elbow_flare", flare_bad, now, persist_s):
                return warnings_cfg.get(
                    "elbow_flare_warning",
                    "Keep your elbow tucked close to your side instead of lifting it out sideways.",
                )

        if "min_elbow_extension_deg" in warnings_cfg:
            arm_angle = summary.get(f"{arm}_elbow_deg")
            bend_bad = arm_angle is not None and float(arm_angle) < float(warnings_cfg["min_elbow_extension_deg"])
            if self._update_persistence("elbow_bend", bend_bad, now, persist_s):
                return warnings_cfg.get(
                    "elbow_bend_warning",
                    "Keep your arm straighter during the shoulder raise instead of bending your elbow.",
                )

        if "max_safe_angle_deg" in warnings_cfg and summary.get("focus_angle_deg") is not None:
            over_bad = float(summary["focus_angle_deg"]) > float(warnings_cfg["max_safe_angle_deg"])
            if self._update_persistence("over_elevation", over_bad, now, persist_s):
                return warnings_cfg.get(
                    "over_elevation_warning",
                    "Stop at shoulder height to avoid shoulder impingement.",
                )

        if "max_shoulder_shrug_ratio" in warnings_cfg and summary.get("shoulder_shrug_ratio") is not None:
            shrug_bad = float(summary["shoulder_shrug_ratio"]) > float(warnings_cfg["max_shoulder_shrug_ratio"])
            if self._update_persistence("shoulder_shrug", shrug_bad, now, persist_s):
                return warnings_cfg.get(
                    "shrug_warning",
                    "Relax your shoulders downward — avoid shrugging to lift your arm.",
                )

        return None

    def _on_landmarks(self, msg: String):
        try:
            summary = json.loads(msg.data)
        except Exception:
            return
        self.latest_summary = summary

        if self.active_exercise is None or summary.get("session_id") != self.active_session_id:
            return  # Frames from the previous selection may still be in flight.
        if self.active_exercise.get("id") in PAGE_ONE_EXERCISES:
            return  # The exercise node processes the camera for this mode.
        if not summary.get("detected") or not summary.get("focus_visible"):
            self.rep_phase = "REST"
            self._angle_window.clear()
            self._violation_since.clear()
            return

        # 1. Biomechanical & Posture Checks ALWAYS come before rep counting
        warnings_cfg = self.active_exercise.get("safety_warnings", {})
        now = time.monotonic()
        warn_text = self._check_biomechanics(summary, now)
        if warn_text is not None:
            self.warning_pub.publish(String(data=f"POSTURE WARNING: {warn_text}"))
            if (now - self.last_warning_time) > 8.0:
                self.last_warning_time = now
                self.sound_pub.publish(String(data="warning"))
                self._speak_and_display(warn_text, use_local_tts=True)
            return  # Pause rep progression while form is unsafe

        # 2. Evaluate median-smoothed joint angle progression
        raw_angle = summary.get("focus_angle_deg")
        if raw_angle is None:
            return
        self._angle_window.append(float(raw_angle))
        angle = statistics.median(self._angle_window)

        t_min = float(self.active_exercise.get("target_angle_min", 40.0))
        t_max = float(self.active_exercise.get("target_angle_max", 80.0))
        rest_angle = float(self.active_exercise.get("rest_angle", 145.0))
        min_rep_s = float(warnings_cfg.get("min_rep_duration_s", 1.2))
        target_reps = int(self.active_exercise.get("target_reps", 5))
        cues = self.active_exercise.get("cues", {})

        # Handle both decreasing-angle exercises (elbow flexion: 150 -> 55)
        # and increasing-angle exercises (shoulder abduction: 30 -> 90)
        flexion_is_smaller = t_max < rest_angle

        if self.rep_phase == "REST":
            reached_target = (t_min <= angle <= t_max) if flexion_is_smaller else (angle >= t_min)
            if reached_target:
                self.rep_phase = "FLEXED"
                self.rep_start_time = now
                self.warning_pub.publish(String(data="Good position — return slowly"))
                self._speak_and_display(cues.get("flexed", "Great reach! Return slowly."), use_local_tts=False)

        elif self.rep_phase == "FLEXED":
            # Cap the tolerance for short movements so holding the target cannot count a return.
            if flexion_is_smaller:
                returned_rest = angle >= max(rest_angle - 15, (rest_angle + t_max) / 2)
            else:
                returned_rest = angle <= min(rest_angle + 15, (rest_angle + t_min) / 2)
            if returned_rest:
                elapsed = now - self.rep_start_time
                if elapsed < min_rep_s:
                    speed_warn = warnings_cfg.get("speed_warning", "Move slower for safer muscle control.")
                    self.warning_pub.publish(String(data=f"PACE WARNING: {speed_warn}"))
                    if (now - self.last_warning_time) > 4.0:
                        self.last_warning_time = now
                        self.sound_pub.publish(String(data="warning"))
                        self._speak_and_display(speed_warn, use_local_tts=True)
                else:
                    self.rep_count += 1
                    self.rep_status_pub.publish(String(data=f"{self.rep_count} / {target_reps} reps"))
                    self.warning_pub.publish(String(data="Form good"))
                    if self.rep_count >= target_reps:
                        self.sound_pub.publish(String(data="victory"))
                        done_msg = cues.get("completed", "Exercise complete! Great work.")
                        self._speak_and_display(done_msg, use_local_tts=True)
                        self._finish_session()
                    else:
                        self.sound_pub.publish(String(data="rep_complete"))
                        self._speak_and_display(
                            f"Rep {self.rep_count} of {target_reps}. {cues.get('rep_done', '')}",
                            use_local_tts=True,
                        )
                self.rep_phase = "REST"

    # -----------------------------------------------------------------
    # Local Q&A + Anonymized Gemini Live Fallback
    # -----------------------------------------------------------------
    def _give_local_basic_info(self):
        if not self.active_exercise:
            self._speak_and_display(
                "No exercise is active right now. Pick one on your phone or ask me to suggest a routine.",
                use_local_tts=True,
            )
            return
        goal = self.active_exercise.get("goal", "")
        form = self.active_exercise.get("faq", {}).get("form", "")
        self._speak_and_display(f"{self.active_exercise['name']}: {goal} {form}", use_local_tts=True)

    def _ask_gemini_more_details(self):
        if not self.gemini_online:
            if self.active_exercise:
                msg = (
                    f"{self.active_exercise['name']}: {self.active_exercise.get('goal', '')} "
                    f"{self.active_exercise.get('faq', {}).get('form', '')}"
                ).strip()
            else:
                msg = "No exercise is active right now. Select an exercise button first to hear form details."
            self._speak_and_display(msg, use_local_tts=True)
            return

        ex_context = "None selected"
        if self.active_exercise:
            ex_context = f"{self.active_exercise['name']} - {self.active_exercise.get('goal', '')}. "
            if self.active_exercise.get("id") not in PAGE_ONE_EXERCISES:
                ex_context += f"Target angle: {self.active_exercise.get('target_angle_min')}-{self.active_exercise.get('target_angle_max')} deg."
        prompt = (
            f"The user asked for more details. Current exercise: {ex_context}. "
            f"Latest anonymized posture metrics: {json.dumps(self.latest_summary)}. "
            "Explain clearly and encouragingly in 2-3 spoken sentences why this movement helps "
            "and what safe form cues to keep in mind."
        )
        self._forward_to_gemini(prompt)

    def _ask_gemini_routine_suggestion(self):
        if not self.gemini_online:
            self._speak_and_display(
                "Offline routine suggestion: start with Left Elbow Flexion for 5 slow reps, "
                "then try Seated Shoulder Raise with your torso upright.",
                use_local_tts=True,
            )
            return

        brief_catalog = [
            {"id": ex["id"], "name": ex["name"], "goal": ex["goal"], "target_reps": ex["target_reps"]}
            for ex in self.catalog.values() if "target_reps" in ex
        ]
        prompt = (
            "The user clicked 'Suggest me a routine'. Warmly ask what kind of workout or goal they want "
            "to focus on today, and briefly mention TrainerBot supports Pull-ups, Dips, and Seated Forward Lean. "
            "If they name one, explain its benefits concisely and ask them to confirm to start. Keep replies to 2-3 spoken sentences."
        )
        self._forward_to_gemini(prompt)

    def _forward_to_gemini(self, prompt_text: str):
        self.coach_msg_pub.publish(String(data="Asking Gemini Live Coach..."))
        self.gemini_prompt_pub.publish(String(data=prompt_text))

    def _speak_and_display(self, text: str, use_local_tts: bool = True):
        self.coach_msg_pub.publish(String(data=text))
        if use_local_tts and not (self.gemini_online and self.mic_active):
            self.tts_pub.publish(String(data=text))


def main(args=None):
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    node = RehabCoachNode()
    try:
        # Let Python handle Ctrl+C promptly even when no ROS messages are arriving.
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok() and node.active_exercise is not None:
            node.follow_pub.publish(Bool(data=False))
            node._finish_session("shutdown")
            node.active_ex_pub.wait_for_all_acked(Duration(seconds=1))
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
