"""Remember one set between camera frames and give Node-RED its score and timings."""

from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4


EXERCISE_NAMES = {
    "pull_up": "Pull-ups",
    "dip": "Dips",
    "core_reach": "Seated Forward Lean",
}
EXTENDED_DEGREES = 150
BENT_DEGREES = 90
UPRIGHT_HIP_DEGREES = 85
FLEXED_HIP_DEGREES = 65


class ExerciseSet:
    """The game creates one ExerciseSet per round, with its own score and timings."""

    def __init__(self, exercise_id):
        self.exercise_id = exercise_id
        # Two sets of dips need distinct filenames, even on the same day.
        self.session_id = str(uuid4())
        # UTC dates label the report. The monotonic stopwatch measures elapsed
        # time even if the Pi's calendar clock is adjusted during the set.
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.stopwatch_start = monotonic()
        self.reps = []  # One timing record per completed rep. The list length is the score.
        # Each visible side must do its own full cycle: left or right elbow, or left or right hip.
        # A joint gets an entry at rest, then a start time when it moves away.
        self.rep_start_times = {}
        self.reached_target = set()

    def count_rep_if_complete(self, left_angle, right_angle=None):
        """Check one frame and tell the game when to publish a new score.

        A rep starts at rest, reaches the target and returns to rest.
        The joint angle closes and opens again: for example a seated hip goes
        from 90° upright to 60° on the reach and back to 90°.
        """
        if self.exercise_id == "core_reach":
            rest_angle, target_angle = UPRIGHT_HIP_DEGREES, FLEXED_HIP_DEGREES
        else:
            rest_angle, target_angle = EXTENDED_DEGREES, BENT_DEGREES
        angles = {"left": left_angle, "right": right_angle}
        elapsed_seconds = round(monotonic() - self.stopwatch_start, 3)
        completed_start = None
        for joint, angle in angles.items():
            if angle is None:
                self.rep_start_times.pop(joint, None)
                self.reached_target.discard(joint)
                continue  # The other side can still complete the rep.

            if angle >= rest_angle:
                if joint in self.reached_target and completed_start is None:
                    completed_start = self.rep_start_times[joint]
                self.rep_start_times[joint] = None  # Ready to move away from rest.
                self.reached_target.discard(joint)
            elif joint in self.rep_start_times:
                if self.rep_start_times[joint] is None:
                    self.rep_start_times[joint] = elapsed_seconds
                if angle <= target_angle:
                    self.reached_target.add(joint)

        if completed_start is None:
            return False
        self._save_rep_timing(completed_start, elapsed_seconds)
        # Count one movement once, even when one side finishes a frame later.
        # Only joints already back at rest can start the next rep immediately.
        self.rep_start_times = {joint: None for joint, start in self.rep_start_times.items() if start is None}
        self.reached_target.clear()
        return True

    def _save_rep_timing(self, start_seconds, finish_seconds):
        """Record this rep's duration and the gap from the previous rep."""
        # On the first rep these two fields stay empty in the report.
        seconds_between_finishes = None
        pause_before_rep = None
        # If the last rep ended at 4 s and this one goes from 7 s to 9 s,
        # duration is 2 s, pause is 3 s, and interval between finishes is 5 s.
        if self.reps:
            previous_finish_seconds = self.reps[-1]["elapsed_seconds"]
            seconds_between_finishes = round(finish_seconds - previous_finish_seconds, 3)
            pause_before_rep = round(start_seconds - previous_finish_seconds, 3)

        self.reps.append({
            "number": len(self.reps) + 1,
            "elapsed_seconds": finish_seconds,
            "duration_seconds": round(finish_seconds - start_seconds, 3),
            "interval_seconds": seconds_between_finishes,
            "pause_seconds": pause_before_rep,
        })

    def to_record(self, *, finished=False):
        """Give Node-RED a snapshot at the start, after a rep, or when the set ends.

        An active record updates the score. The finished record tells the laptop
        to save the report, whether the user stopped or chose another exercise.
        """
        if self.exercise_id == "core_reach":
            counting_rule = {
                "upright_hip_degrees": UPRIGHT_HIP_DEGREES,
                "flexed_hip_degrees": FLEXED_HIP_DEGREES,
            }
        else:
            counting_rule = {
                "extended_degrees": EXTENDED_DEGREES,
                "bent_degrees": BENT_DEGREES,
                "tracked_elbows": "either",
            }
        return {
            "session_id": self.session_id,
            "exercise": self.exercise_id,
            "exercise_name": EXERCISE_NAMES[self.exercise_id],
            "counting_rule": counting_rule,
            "started_at": self.started_at,
            "ended_at": datetime.now(timezone.utc).isoformat() if finished else None,
            "status": "finished" if finished else "active",
            "elapsed_seconds": round(monotonic() - self.stopwatch_start, 3),
            "rep_count": len(self.reps),
            "reps": self.reps.copy(),  # Later reps belong to a later snapshot.
        }
