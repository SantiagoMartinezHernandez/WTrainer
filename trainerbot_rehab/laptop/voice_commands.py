"""Map local speech recognition results to the same exercise IDs as the dashboard."""


_STOP_VERBS = ("stop", "end", "finish", "cancel", "quit", "pause")
_STOP_NOUNS = ("session", "exercise", "workout", "set", "game", "routine", "training")
_STOP_FILLERS = ("the", "this", "my", "current", "our")
_STOP_PHRASES = (
    " i am done ",
    " i m done ",
    " im done ",
    " we are done ",
    " we re done ",
    " all done ",
    " that s enough ",
    " thats enough ",
    " stop now ",
    " stop please ",
    " please stop ",
    " end now ",
    " finish now ",
)


def is_stop_phrase(words) -> bool:
    """Return True when the spoken words clearly ask to stop or end the workout."""
    phrase = " " + " ".join(words) + " "
    if any(p in phrase for p in _STOP_PHRASES):
        return True
    for i, tok in enumerate(words):
        if tok not in _STOP_VERBS:
            continue
        for j in (i + 1, i + 2):
            if j >= len(words):
                break
            nxt = words[j]
            if nxt in _STOP_NOUNS:
                return True
            if j == i + 1 and nxt not in _STOP_FILLERS:
                break
    return False


def command_from_words(words):
    # Spaces at both ends let us match whole phrases, even at the start of a sentence.
    phrase = " " + " ".join(words) + " "
    if is_stop_phrase(words):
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
    if " shoulder raise " in phrase or " shoulder abduction " in phrase:
        return "shoulder_abduction"
    if " core reach " in phrase or " core lean " in phrase or " seated core " in phrase:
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
    """Detect explicit conversational exercise mentions before confirmation."""
    phrase = " " + " ".join(words) + " "
    if " pull up " in phrase or " pull ups " in phrase or any(w in words for w in ("pullup", "pullups")):
        return "pull_up"
    if (" dip " in phrase or " dips " in phrase
            or " push up " in phrase or " push ups " in phrase
            or any(w in words for w in ("dip", "dips", "pushup", "pushups"))):
        return "dip"
    if " forward lean " in phrase or " core reach " in phrase:
        return "core_reach"
    if " left elbow " in phrase or " left arm " in phrase:
        return "left_elbow_flexion"
    if " right elbow " in phrase or " right arm " in phrase:
        return "right_elbow_flexion"
    if " shoulder raise " in phrase or " shoulder abduction " in phrase:
        return "shoulder_abduction"
    return None
