"""Calculate the elbow angle using the dot product of two vectors."""

import math


def elbow_angle_degrees(shoulder, elbow, wrist):
    """Measure the angle at the elbow in the camera picture. A straight arm gives 180°."""
    if shoulder != elbow and wrist != elbow:
        # Arrow 1: from the elbow to the shoulder.
        upper_x = shoulder[0] - elbow[0]
        upper_y = shoulder[1] - elbow[1]

        # Arrow 2: from the elbow to the wrist.
        forearm_x = wrist[0] - elbow[0]
        forearm_y = wrist[1] - elbow[1]

        # Multiply matching coordinates and add them.
        dot_product = upper_x * forearm_x + upper_y * forearm_y

        # Pythagoras: length = square root of (x squared + y squared).
        upper_length = math.sqrt(upper_x**2 + upper_y**2)
        forearm_length = math.sqrt(forearm_x**2 + forearm_y**2)

        cosine = dot_product / (upper_length * forearm_length)

        # Keep rounding errors within the range accepted by inverse cosine.
        if cosine > 1:
            cosine = 1
        elif cosine < -1:
            cosine = -1

        angle = math.degrees(math.acos(cosine))
        return angle
    else:
        return None  # An arrow needs two different points.
