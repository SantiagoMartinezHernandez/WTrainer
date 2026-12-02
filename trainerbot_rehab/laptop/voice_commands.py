"""Map local speech recognition results to the same exercise IDs as the dashboard."""

def command_from_words(words):
    # Spaces at both ends let us match whole phrases, even at the start of a sentence.
    phrase = " " + " ".join(words) + " "
    if " end session " in phrase or " finish set " in phrase:
        return "stop"
    if "details" in words or " explain more " in phrase:
        return "more_details"
    if "routine" in words:
        return "suggest_routine"
    if " pull up " in phrase or " pull ups " in phrase or "pullup" in words or "pullups" in words:
        return "pull_up"
    if "dip" in words or "dips" in words:
        return "dip"
    if " left elbow " in phrase:
        return "left_elbow_flexion"
    if " right elbow " in phrase:
        return "right_elbow_flexion"
    if "shoulder" in words:
        return "shoulder_abduction"
    if "core" in words or "lean" in words:
        return "seated_core_lean"
    if "start" in words or "begin" in words:
        return "start"
    return None
