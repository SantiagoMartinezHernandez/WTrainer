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
        running_mode=vision.RunningMode.IMAGE,
    )
    return vision.PoseLandmarker.create_from_options(detector_options)


def landmark_to_pixel(landmark, width, height):
    """Scale x by image width and y by height so both distances are in pixels."""
    return (int(landmark.x * width), int(landmark.y * height))


def find_visible_pose_pixels(frame, pose_detector, landmark_indices):
    """Find the requested landmarks on the first person and return their pixels."""
    import cv2
    import mediapipe as mp

    # Convert OpenCV's BGR picture to the RGB format MediaPipe expects.
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mediapipe_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
    pose_result = pose_detector.detect(mediapipe_image)

    if not pose_result.pose_landmarks:
        return None

    person_landmarks = pose_result.pose_landmarks[0]
    points = [person_landmarks[index] for index in landmark_indices]
    for point in points:
        if point.visibility is None or point.visibility <= 0.5:
            return None  # One unreliable joint is enough to lose the angle for this frame.
    height, width = frame.shape[:2]
    return tuple(landmark_to_pixel(point, width, height) for point in points)


def measure_elbow_angles_and_draw_arms(frame, pose_detector):
    """Measure both elbows in one camera frame and draw them on the preview."""
    import cv2

    # Shoulder, elbow, wrist for the left arm, then the same three for the right.
    points = find_visible_pose_pixels(frame, pose_detector, (11, 13, 15, 12, 14, 16))
    if points is None:
        return None, None

    left_arm, right_arm = points[:3], points[3:]
    left_angle = elbow_angle_degrees(*left_arm)
    right_angle = elbow_angle_degrees(*right_arm)
    if left_angle is None or right_angle is None:
        return None, None

    arm_color_bgr = (0, 255, 0)
    for shoulder, elbow, wrist in (left_arm, right_arm):
        cv2.line(frame, shoulder, elbow, arm_color_bgr, 3)
        cv2.line(frame, elbow, wrist, arm_color_bgr, 3)
        for point in (shoulder, elbow, wrist):
            cv2.circle(frame, point, 6, arm_color_bgr, -1)

    return left_angle, right_angle
