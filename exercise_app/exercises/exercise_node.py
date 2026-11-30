"""Run the exercises on Page 1. Start reading at process_and_publish_camera_frame."""

import base64
import json
import signal
from time import monotonic

import cv2
import numpy as np
import rclpy
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String

from .arm_tracking import create_pose_detector, measure_elbow_angles_and_draw_arms
from .forward_lean_angle import measure_lean_and_draw_torso
from .exercise_set import EXERCISE_NAMES, ExerciseSet


class ExerciseNode(Node):
    """One running game on the Pi. It creates a fresh ExerciseSet for each round."""

    def __init__(self):
        super().__init__("exercise_node")
        self.current_set = None   # The ExerciseSet holds this round's reps and its report ID.
        self.selection_id = None  # The coach's ID identifies the request that started the round.
        self.pose_detector = None
        self.starting_torso_angle = None
        self.last_frame = 0
        self.last_preview = 0

        # Our two outputs to Node-RED. Keep the last ten score updates for a
        # reconnecting dashboard. For the live preview, only the latest picture matters.
        history = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.session = self.create_publisher(String, "/trainerbot/exercises/session", history)
        self.preview = self.create_publisher(String, "/trainerbot/exercises/preview", 1)
        # Our two inputs. ROS calls on_selection when the shared choice arrives
        # and on_frame when the camera supplies a JPEG. Request the current choice at startup.
        selection = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, "/trainerbot/active_exercise", self.on_selection, selection)
        self.create_subscription(CompressedImage, "/image_raw/compressed", self.on_frame, 1)

    def process_and_publish_camera_frame(self, camera_frame):
        """Measure the chosen movement, update the set and show the picture."""
        if self.current_set.exercise_id == "core_reach":
            angle = self.measure_core_reach(camera_frame)
            rep_completed = self.current_set.count_rep_if_complete(angle)
            status = "Show your left shoulder, hip and knee from the side."
            preview_angle = None
            if angle is not None:
                preview_angle = max(0, angle)  # The gauge shows forward lean only.
                status = f"Forward lean: {preview_angle:.0f}°"
        else:
            left, right = measure_elbow_angles_and_draw_arms(camera_frame, self.pose_detector)
            rep_completed = self.current_set.count_rep_if_complete(left, right)
            preview_angle = left  # Keep the single gauge on the left elbow.
            status = "Show both shoulders, elbows and wrists."
            if left is not None and right is not None:
                status = f"Left elbow: {left:.0f}° (gauge) · Right elbow: {right:.0f}°"

        # Both measurements use the same start → target → return rep counter.
        if rep_completed:
            self.publish_score()

        # Check every processed frame for reps. Send at most five previews per
        # second over Wi-Fi, each with the gauge reading from that picture.
        if self.last_frame - self.last_preview >= 0.2:
            self.last_preview = self.last_frame
            self.publish_preview(status, preview_angle, camera_frame)

    def measure_core_reach(self, camera_frame):
        tilt = measure_lean_and_draw_torso(camera_frame, self.pose_detector)
        if tilt is None:
            return None
        # Sit upright before starting. The first clear frame sets zero for this set.
        if self.starting_torso_angle is None:
            self.starting_torso_angle = tilt
        return tilt - self.starting_torso_angle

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
        self.starting_torso_angle = None
        self.publish_score()  # Send the initial record so Page 1 shows zero reps.
        self.publish_preview("Waiting for the robot camera.")
        self.last_frame = self.last_preview = 0
        try:
            self.pose_detector = create_pose_detector()
        except (RuntimeError, OSError, ValueError, ImportError) as error:
            self.get_logger().error(f"Could not start pose tracking: {error}")
            self.finish_set()
            self.publish_preview("Pose tracking unavailable. End the session and choose an exercise to retry.")

    def on_frame(self, message):
        if self.current_set is None:
            return
        now = monotonic()
        if self.last_frame and now - self.last_frame > 2:
            self.current_set.count_rep_if_complete(None)  # Missing frames break an unfinished rep.
        self.last_frame = now
        # The driver sends JPEG bytes. OpenCV decodes them into a picture we
        # can draw on, just like the frame returned by the old camera_capture.read().
        data = np.frombuffer(message.data, dtype=np.uint8)
        camera_frame = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        if camera_frame is None:
            self.current_set.count_rep_if_complete(None)
        else:
            self.process_and_publish_camera_frame(camera_frame)

    def publish_preview(self, status, angle=None, frame=None):
        """Send one screen update. A status alone clears the old picture."""
        preview = {"status": status, "angle_degrees": angle}
        if self.current_set is not None:
            preview["exercise_id"] = self.current_set.exercise_id
        if frame is not None:
            height, width = frame.shape[:2]
            if width > 480:
                frame = cv2.resize(frame, (480, round(height * 480 / width)))
            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 55])
            if ok:
                # Base64 lets the JPEG travel as text alongside the angle in one JSON message.
                preview["image"] = base64.b64encode(jpeg).decode("ascii")
        self.preview.publish(String(data=json.dumps(preview)))

    def publish_score(self, *, finished=False):
        """Node-RED uses this record for both the score on screen and the saved report."""
        record = self.current_set.to_record(finished=finished)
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
