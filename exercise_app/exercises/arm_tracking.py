"""Read MediaPipe landmarks and draw the measured left arm."""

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


def find_visible_left_arm(frame, pose_detector):
    """Find the shoulder, elbow and wrist of the first person in the picture."""
    # MediaPipe's indices for the left shoulder, elbow and wrist.
    return find_visible_pose_pixels(frame, pose_detector, (11, 13, 15))


def measure_angle_and_draw_arm(frame, pose_detector):
    """Return the elbow angle (or None). Draw directly onto the dashboard's preview frame."""
    import cv2

    left_arm_pixels = find_visible_left_arm(frame, pose_detector)
    if left_arm_pixels is None:
        return None

    shoulder, elbow, wrist = left_arm_pixels
    angle_degrees = elbow_angle_degrees(shoulder, elbow, wrist)
    if angle_degrees is None:
        return None

    arm_color_bgr = (0, 255, 0)
    cv2.line(frame, shoulder, elbow, arm_color_bgr, 3)
    cv2.line(frame, elbow, wrist, arm_color_bgr, 3)
    for point in left_arm_pixels:
        cv2.circle(frame, point, 6, arm_color_bgr, -1)

    return angle_degrees
