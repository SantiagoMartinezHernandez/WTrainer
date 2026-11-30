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
FORWARD_LEAN_DEGREES = 20  # Demo target, measured from the seated starting pose.
RETURN_TOLERANCE_DEGREES = 5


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
        self.waiting_for = "start_posture"
        self.rep_start_seconds = None

    def count_rep_if_complete(self, angle_degrees, right_elbow_degrees=None):
        """Check one frame and tell the game when to publish a new score.

        A rep starts at rest, reaches the target and returns to rest.
        For dips both elbows go through those postures together. For a forward lean,
        the readings are measured from the seated start, for example 0°, 22°, 3°.
        """
        forward_lean = self.exercise_id == "core_reach"
        if angle_degrees is None or (not forward_lean and right_elbow_degrees is None):
            # A tracking gap breaks the current movement. Completed reps stay in the list.
            self.waiting_for = "start_posture"
            self.rep_start_seconds = None
            return False

        if forward_lean:
            at_start = abs(angle_degrees) <= RETURN_TOLERANCE_DEGREES
            at_target = angle_degrees >= FORWARD_LEAN_DEGREES
        else:
            at_start = angle_degrees >= EXTENDED_DEGREES and right_elbow_degrees >= EXTENDED_DEGREES
            at_target = angle_degrees <= BENT_DEGREES and right_elbow_degrees <= BENT_DEGREES

        elapsed_seconds = round(monotonic() - self.stopwatch_start, 3)
        if at_start:
            # A return counts only after reaching the target.
            rep_completed = self.waiting_for == "return_to_start"
            if rep_completed:
                self._save_rep_timing(elapsed_seconds)
            # Coming back to the start also gets the next rep ready.
            self.waiting_for = "target"
            self.rep_start_seconds = None
            return rep_completed

        if self.waiting_for == "target":
            # Start the rep clock on the first frame away from the start position.
            if self.rep_start_seconds is None:
                self.rep_start_seconds = elapsed_seconds
            if at_target:
                self.waiting_for = "return_to_start"
        return False

    def _save_rep_timing(self, finish_seconds):
        """Record this rep's duration and the gap from the previous rep."""
        # On the first rep these two fields stay empty in the report.
        seconds_between_finishes = None
        pause_before_rep = None
        # If the last rep ended at 4 s and this one goes from 7 s to 9 s,
        # duration is 2 s, pause is 3 s, and interval between finishes is 5 s.
        if self.reps:
            previous_finish_seconds = self.reps[-1]["elapsed_seconds"]
            seconds_between_finishes = round(finish_seconds - previous_finish_seconds, 3)
            pause_before_rep = round(self.rep_start_seconds - previous_finish_seconds, 3)

        self.reps.append({
            "number": len(self.reps) + 1,
            "elapsed_seconds": finish_seconds,
            "duration_seconds": round(finish_seconds - self.rep_start_seconds, 3),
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
                "lean_degrees": FORWARD_LEAN_DEGREES,
                "return_degrees": RETURN_TOLERANCE_DEGREES,
            }
        else:
            counting_rule = {
                "extended_degrees": EXTENDED_DEGREES,
                "bent_degrees": BENT_DEGREES,
                "both_elbows_required": True,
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
