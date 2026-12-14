"""Run the exercises on Page 1. Start reading at process_and_publish_camera_frame."""

import base64
import json
import signal
from time import monotonic
from uuid import uuid4

import cv2
import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from trainerbot_rehab.common.auto_luminosity import AutoLuminosity
from trainerbot_rehab.common.joint_angles import (
    build_anonymized_landmark_summary,
    framing_observation,
)

from .arm_tracking import create_pose_detector, detect_person, measure_elbow_angles_and_draw_arms
from .forward_lean_angle import measure_hip_angles_and_draw_torso
from .exercise_set import EXERCISE_NAMES, ExerciseSet


class ExerciseNode(Node):
    """One running game on the Pi. It creates a fresh ExerciseSet for each round."""

    def __init__(self):
        super().__init__("exercise_node")
        self.current_set = None   # The ExerciseSet holds this round's reps and its report ID.
        self.selection_id = None  # The coach's ID identifies the request that started the round.
        # Number sets within this run so the dashboard can recognize replays even if the Pi clock changes.
        self.node_run_id = str(uuid4())
        self.set_number = 0
        self.auto_luma = AutoLuminosity()
        self.pose_detector = None
        self.last_frame_ms = 0
        self.last_preview_slot = -1

        # Our two outputs to Node-RED. Keep the last ten score updates for a
        # reconnecting dashboard. For the live preview, only the latest picture matters.
        history = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.session = self.create_publisher(String, "/trainerbot/exercises/session", history)
        self.preview = self.create_publisher(String, "/trainerbot/exercises/preview", 1)
        self.framing = self.create_publisher(String, "/trainerbot/target_observation", 1)
        self.landmarks = self.create_publisher(String, "/trainerbot/anonymized_landmarks", 1)
        # Our two inputs. ROS calls on_selection when the shared choice arrives
        # and on_frame when the camera supplies a JPEG. Request the current choice at startup.
        selection = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, "/trainerbot/active_exercise", self.on_selection, selection)
        # Some camera drivers offer best-effort delivery, others reliable. Accept both.
        camera_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(CompressedImage, "/image_raw/compressed", self.on_frame, camera_qos)

    def process_and_publish_camera_frame(self, camera_frame):
        """Measure the chosen movement, update the set and show the picture."""
        person = None
        tracking_status = None
        if self.pose_detector is None:
            tracking_status = "Camera is live. Pose tracking unavailable. End the set and select an exercise to retry."
        else:
            try:
                person = detect_person(camera_frame, self.pose_detector, self.last_frame_ms)
            except (RuntimeError, ValueError, cv2.error) as error:
                # A tracking failure is a missing measurement. The camera still has a picture.
                self.get_logger().error(f"Pose tracking failed: {error}", throttle_duration_sec=5)
                tracking_status = "Camera is live. Pose tracking failed on this frame."
        if self.current_set.exercise_id == "core_reach":
            left, right = measure_hip_angles_and_draw_torso(camera_frame, person)
            joint_name = "hip"
            status = "Sit sideways so the camera can see one shoulder, hip and knee."
        else:
            # Santi uses shoulders for framing; we use the same pose to count elbow reps.
            self.publish_framing(person)
            left, right = measure_elbow_angles_and_draw_arms(camera_frame, person)
            joint_name = "elbow"
            status = "Show one arm from shoulder to wrist."

        # Reuse the already-detected pose landmarks to stream posture hallmarks for Gemini Live.
        focus_joints = [11, 23, 25] if self.current_set.exercise_id == "core_reach" else [11, 13, 15]
        summary = build_anonymized_landmark_summary(person, focus_joints, min_visibility=0.50)
        summary["session_id"] = self.selection_id
        summary["exercise"] = self.current_set.exercise_id
        self.landmarks.publish(String(data=json.dumps(summary)))

        preview_angle = left if left is not None else right
        if left is not None:
            status = f"Left {joint_name}: {left:.0f}° (gauge)"
            if right is not None:
                status += f" · Right {joint_name}: {right:.0f}°"
        elif right is not None:
            status = f"Right {joint_name}: {right:.0f}° (gauge)"

        # A complete start → target → return on either visible side counts once.
        if self.current_set.count_rep_if_complete(left, right):
            self.publish_score()

        # Score every processed frame. Send the first preview in each 100 ms
        # interval so a 15 fps camera can supply 10 compact pictures per second.
        preview_slot = self.last_frame_ms // 100
        if preview_slot != self.last_preview_slot:
            self.last_preview_slot = preview_slot
            self.publish_preview(tracking_status or status, preview_angle, camera_frame)

    def publish_framing(self, person):
        observation = framing_observation(person, min_visibility=0.60, session_id=self.selection_id)
        self.framing.publish(String(data=json.dumps(observation)))

    def on_selection(self, message):
        """Finish the previous round before starting a different one."""
        # The coach sends JSON text such as {"id": "dip", "session_id": "..."} or {} to stop.
        choice = json.loads(message.data)
        exercise = choice.get("id")
        selection_id = choice.get("session_id")
        if self.current_set and self.current_set.exercise_id == exercise and self.selection_id == selection_id:
            return  # The coach can repeat a selection. Keep counting the same set.

        self.finish_set()
        if exercise not in EXERCISE_NAMES:
            self.publish_preview("Choose an exercise to see your set.")
            return  # Idle or one of Santi's guided exercises.

        self.selection_id = selection_id
        self.current_set = ExerciseSet(exercise)
        self.set_number += 1
        self.publish_score()  # Send the initial record so Page 1 shows zero reps.
        self.publish_preview("Waiting for the robot camera.")
        self.last_frame_ms = 0
        self.last_preview_slot = -1
        try:
            self.pose_detector = create_pose_detector()
        except (RuntimeError, OSError, ValueError, ImportError) as error:
            self.get_logger().error(f"Could not start pose tracking: {error}")
            self.publish_preview("Pose tracking unavailable. Waiting for the robot camera.")

    def on_frame(self, message):
        if self.current_set is None:
            return
        now_ms = int(monotonic() * 1000)
        if self.last_frame_ms and now_ms - self.last_frame_ms > 2000:
            self.current_set.count_rep_if_complete(None)  # Missing frames break an unfinished rep.
        # MediaPipe video frames require strictly increasing millisecond timestamps.
        self.last_frame_ms = max(now_ms, self.last_frame_ms + 1)
        # The driver sends JPEG bytes. OpenCV decodes them into a picture we
        # can draw on, just like the frame returned by the old camera_capture.read().
        data = np.frombuffer(message.data, dtype=np.uint8)
        camera_frame = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        if camera_frame is None:
            self.current_set.count_rep_if_complete(None)
            if self.current_set.exercise_id != "core_reach":
                self.publish_framing(None)
        else:
            camera_frame = self.auto_luma.adjust(camera_frame)
            self.process_and_publish_camera_frame(camera_frame)

    def publish_preview(self, status, angle=None, frame=None):
        """Send one screen update. A status alone clears the old picture."""
        preview = {"status": status, "angle_degrees": angle}
        if self.current_set is not None:
            preview["exercise_id"] = self.current_set.exercise_id
            preview["session_id"] = self.current_set.session_id
        if frame is not None:
            height, width = frame.shape[:2]
            if width > 360:
                frame = cv2.resize(frame, (360, round(height * 360 / width)))
            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 38])
            if ok:
                # Base64 lets the JPEG travel as text alongside the angle in one JSON message.
                preview["image"] = base64.b64encode(jpeg).decode("ascii")
        self.preview.publish(String(data=json.dumps(preview)))

    def publish_score(self, *, finished=False):
        """Node-RED uses this record for both the score on screen and the saved report."""
        record = self.current_set.to_record(finished=finished)
        record["node_run_id"] = self.node_run_id
        record["set_number"] = self.set_number
        # ROS String carries text. Node-RED reads this JSON back into an object.
        self.session.publish(String(data=json.dumps(record)))

    def finish_set(self):
        """Send the final score once and release the pose detector for the next set."""
        if self.current_set is None:
            return
        self.publish_score(finished=True)  # Node-RED saves the PDF.
        self.current_set = None
        if self.pose_detector is not None:
            self.pose_detector.close()
            self.pose_detector = None


def main(args=None):
    # Ctrl+C and a launch shutdown both leave through finally, where the last
    # set can be sent while its ROS publisher is still running.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    node = ExerciseNode()
    try:
        while rclpy.ok():
            # Handle a selection or camera callback, then check again for shutdown.
            rclpy.spin_once(node, timeout_sec=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if node.current_set and rclpy.ok():
            node.finish_set()
            node.session.wait_for_all_acked(Duration(seconds=1))
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
