"""Read MediaPipe landmarks and draw both measured arms."""

import os
from pathlib import Path

from .elbow_angle import elbow_angle_degrees


def create_pose_detector():
    """Load the local pose model once when a set starts. Every frame reuses it."""
    from mediapipe.tasks.python import BaseOptions, vision

    default_model = Path.home() / "trainerbot-elbow/models/pose_landmarker_lite.task"
    model_path = Path(os.getenv("POSE_LANDMARKER_MODEL_PATH") or default_model).expanduser()
    if not model_path.is_file():
        raise FileNotFoundError(f"Set POSE_LANDMARKER_MODEL_PATH to the local pose model. Missing {model_path}")

    detector_options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
    )
    return vision.PoseLandmarker.create_from_options(detector_options)


def landmark_to_pixel(landmark, width, height):
    """Scale x by image width and y by height so both distances are in pixels."""
    return (int(landmark.x * width), int(landmark.y * height))


def detect_person(frame, pose_detector, timestamp_ms):
    """Video mode tracks the previous pose between frames while it is visible."""
    import cv2
    import mediapipe as mp

    # Convert OpenCV's BGR picture to the RGB format MediaPipe expects.
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mediapipe_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
    pose_result = pose_detector.detect_for_video(mediapipe_image, timestamp_ms)

    return pose_result.pose_landmarks[0] if pose_result.pose_landmarks else None


def visible_joint_pixels(frame, person, landmark_indices):
    """Return pixels only when all the joints for this measurement can be seen."""
    if person is None:
        return None
    points = [person[index] for index in landmark_indices]
    for point in points:
        if point.visibility is None or point.visibility <= 0.5:
            return None
        if not (0 <= point.x < 1 and 0 <= point.y < 1):
            return None  # MediaPipe can estimate a joint outside the picture.
    height, width = frame.shape[:2]
    return tuple(landmark_to_pixel(point, width, height) for point in points)


def measure_elbow_angles_and_draw_arms(frame, person):
    """Measure visible arms using the same landmarks as auto-framing."""
    left = visible_joint_pixels(frame, person, (11, 13, 15))
    right = visible_joint_pixels(frame, person, (12, 14, 16))
    return measure_and_draw_arm(frame, left), measure_and_draw_arm(frame, right)


def measure_and_draw_arm(frame, points):
    import cv2

    if points is None:
        return None
    shoulder, elbow, wrist = points
    angle = elbow_angle_degrees(shoulder, elbow, wrist)
    if angle is None:
        return None

    arm_color_bgr = (0, 255, 0)
    cv2.line(frame, shoulder, elbow, arm_color_bgr, 3)
    cv2.line(frame, elbow, wrist, arm_color_bgr, 3)
    for point in points:
        cv2.circle(frame, point, 6, arm_color_bgr, -1)
    return angle
