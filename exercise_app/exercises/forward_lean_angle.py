"""Measure the seated shoulder–hip–knee angle from either side."""

from .arm_tracking import visible_joint_pixels
from .elbow_angle import elbow_angle_degrees as joint_angle_degrees


def measure_hip_angles_and_draw_torso(frame, person):
    """A seated right angle is about 90°. Leaning toward the knees closes it."""
    import cv2

    # Same three-point geometry as the elbow. Here the middle point is the hip.
    left = visible_joint_pixels(frame, person, (11, 23, 25))
    right = visible_joint_pixels(frame, person, (12, 24, 26))
    left_angle = joint_angle_degrees(*left) if left else None
    right_angle = joint_angle_degrees(*right) if right else None

    # Draw the side on the gauge so the person can see both lines of the angle.
    if left_angle is not None or right_angle is not None:
        shoulder, hip, knee = left if left_angle is not None else right
        green = (0, 255, 0)
        cv2.line(frame, hip, shoulder, green, 3)
        cv2.line(frame, hip, knee, green, 3)
        for point in (shoulder, hip, knee):
            cv2.circle(frame, point, 6, green, -1)

    return left_angle, right_angle
