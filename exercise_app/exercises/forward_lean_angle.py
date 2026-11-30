"""Measure a seated forward lean in a side view."""

import math

from .arm_tracking import find_visible_pose_pixels


def forward_lean_degrees(shoulder, hip, knee):
    """Measure the torso's angle from vertical. Positive means forward."""
    if shoulder == hip or knee[0] == hip[0]:
        return None  # We need a torso line and a clear forward direction.

    # The knee tells us which way the person faces in the image.
    forward_direction = 1 if knee[0] > hip[0] else -1
    forward_pixels = (shoulder[0] - hip[0]) * forward_direction
    up_pixels = hip[1] - shoulder[1]  # Image y increases downwards.
    return math.degrees(math.atan2(forward_pixels, up_pixels))


def measure_lean_and_draw_torso(frame, pose_detector):
    """Return the lean angle and draw the measured torso line on the preview."""
    import cv2

    # From the person's left side, MediaPipe gives us shoulder, hip and knee.
    points = find_visible_pose_pixels(frame, pose_detector, (11, 23, 25))
    if points is None:
        return None

    shoulder, hip, knee = points
    angle = forward_lean_degrees(shoulder, hip, knee)
    if angle is None:
        return None

    green = (0, 255, 0)
    cv2.line(frame, hip, shoulder, green, 3)
    for point in points:
        cv2.circle(frame, point, 6, green, -1)
    return angle
