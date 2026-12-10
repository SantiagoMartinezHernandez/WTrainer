"""Map local speech recognition results to the same exercise IDs as the dashboard."""


def command_from_words(words):
    # Spaces at both ends let us match whole phrases, even at the start of a sentence.
    phrase = " " + " ".join(words) + " "
    if (
        " end session " in phrase
        or " finish set " in phrase
        or " finish exercise " in phrase
        or " end exercise " in phrase
        or " stop exercise " in phrase
        or " pause exercise " in phrase
        or " quit exercise " in phrase
        or " cancel exercise " in phrase
        or " stop workout " in phrase
        or " end workout " in phrase
        or " finish workout " in phrase
        or " stop session " in phrase
    ):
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


def is_confirmation(words) -> bool:
    """Return True when a spoken phrase confirms starting a discussed exercise."""
    phrase = " " + " ".join(words) + " "
    if any(
        w in words
        for w in (
            "yes", "yeah", "yep", "sure", "confirm", "confirmed", "ok", "okay",
            "ready", "please", "absolutely", "definitely", "perfect", "alright",
        )
    ):
        return True
    return any(
        p in phrase
        for p in (
            " do it ", " lets do it ", " let s do it ", " lets go ", " let s go ",
            " start it ", " sounds good ", " go ahead ", " let s start ", " lets start ",
            " do that ", " of course ", " sounds great ", " all right ",
        )
    )


_ANALYSIS_TOKENS = frozenset({
    "form", "posture", "frame", "frames", "camera", "see", "looking",
    "angle", "angles", "hallmark", "hallmarks", "landmark", "landmarks",
    "analyze", "analyse", "reps", "rep", "repetition", "repetitions",
    "stats", "statistics", "score", "pace", "progress", "summary",
    "report", "flare", "shrug", "tilt", "torso",
})

_ANALYSIS_PHRASES = (
    " how am i ", " am i doing ", " how did i ", " how was my ",
    " check my ", " look at me ", " how many ",
)


def is_analysis_request(lower_text: str, tokens: list[str]) -> bool:
    """Return True when the user asks to analyze form, camera frames, hallmarks, or reps."""
    if any(tok in _ANALYSIS_TOKENS for tok in tokens):
        return True
    phrase = " " + " ".join(tokens) + " "
    return any(p in phrase for p in _ANALYSIS_PHRASES)


def mentioned_exercise(words) -> str | None:
    """Detect conversational exercise mentions before an explicit start/confirmation."""
    phrase = " " + " ".join(words) + " "
    if " pull up " in phrase or " pull ups " in phrase or any(w in words for w in ("pullup", "pullups", "pull")):
        return "pull_up"
    if (" dip " in phrase or " dips " in phrase
            or " push up " in phrase or " push ups " in phrase
            or any(w in words for w in ("dip", "dips", "pushup", "pushups"))):
        return "dip"
    if " forward lean " in phrase or "core" in words or "lean" in words:
        return "core_reach"
    if " left elbow " in phrase or " left arm " in phrase:
        return "left_elbow_flexion"
    if " right elbow " in phrase or " right arm " in phrase:
        return "right_elbow_flexion"
    if "shoulder" in words or "shoulders" in words:
        return "shoulder_abduction"
    return None
