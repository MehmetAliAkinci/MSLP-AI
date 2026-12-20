"""Deterministic routing for unambiguous requests. Anything uncertain returns None and goes to Qwen.

This favours precision over coverage: a wrong route is worse than a few seconds of inference.
"""
import re

MAX_WORDS = 14
# Conditions, negations, control verbs or a second clause can change what a topic word means.
UNCLEAR = re.compile(
    r"\b(if|unless|suppose|assum\w+|imagine|without|instead|never|not|no|other|else|and|or|but|then)\b|n't\b|[,;:]|[.?!]\s+\S|"
    r"\b(move|drive|turn|rotate|set|raise|lower|increase|decrease|change|adjust|configure|calibrate|reset|"
    r"restart|reboot|start|stop|enable|disable|update|delete|erase|remove|write|send|make|use)\b", re.I)
ASKS_STATE = r"^(is|are|does|do|has|check|show|test|inspect)\b"
FORMS = {
    "sensors": r"^(what|which|list|show)\b.*\b(sensors|hardware|devices)\b.*\b(available|connected|working|online)\b",
    "position": r"^where (am i|are you|are we|is the (robot|device|rig|tag))\b"
                r"|^(what|where|can|could|do|show|determine)\b.*\b(position|location|coordinates)\b",
    "camera": ASKS_STATE + r".*\b(camera|lens)\b",
    "stationary": r"^(is|are)\b.*\b(stationary|moving|motionless|tilted)\b",
    "uwb_why": r"^why\b.*\b(uwb|anchors?|ranging)\b",
    "changes": r"^what('s| has| is| have)? (changed|different|new)\b",
    "full_diagnostic": r"^(run|do|perform|start with)\b.*\b(complete|full)\b.*\b(diagnostics?|check|test)\b",
}
FORMS = {intent: re.compile(pattern, re.I) for intent, pattern in FORMS.items()}


def route(text):
    """Return (intent, reason). The intent is None when the request needs language understanding."""
    text = " ".join(text.split())
    if len(text.split()) > MAX_WORDS:
        return None, "long request"
    unclear = UNCLEAR.search(text)
    if unclear:
        return None, f"contains {unclear.group(0).strip()!r}"
    matches = [intent for intent, form in FORMS.items() if form.search(text)]
    if len(matches) == 1:
        return matches[0], "one clear form"
    return None, "several meanings: " + ", ".join(matches) if matches else "no clear form"
