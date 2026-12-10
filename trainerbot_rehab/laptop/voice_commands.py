"""Map local speech recognition results to the same exercise IDs as the dashboard."""

def command_from_words(words):
    # Spaces at both ends let us match whole phrases, even at the start of a sentence.
    phrase = " " + " ".join(words) + " "
    if " end session " in phrase or " finish set " in phrase:
        return "stop"
    if any(w in words for w in ("details", "detail", "explain", "describe", "instructions")) or " how to " in phrase:
        return "more_details"
    if any(w in words for w in ("routine", "routines", "suggest", "recommend", "workout", "plan")):
        return "suggest_routine"
    if (" pull up " in phrase or " pull ups " in phrase or " chin up " in phrase or " chin ups " in phrase
            or any(w in words for w in ("pullup", "pullups", "chinup", "chinups", "pull"))):
        return "pull_up"
    if any(w in words for w in ("dip", "dips", "deep", "deeps")):
        return "dip"
    if " left elbow " in phrase or " left arm " in phrase or " left curl " in phrase:
        return "left_elbow_flexion"
    if " right elbow " in phrase or " right arm " in phrase or " right curl " in phrase:
        return "right_elbow_flexion"
    if "shoulder" in words or "shoulders" in words or "raise" in words:
        return "shoulder_abduction"
    if "core" in words or "lean" in words or "reach" in words:
        return "seated_core_lean"
    if any(w in words for w in ("start", "begin", "resume", "follow")):
        return "start"
    return None
