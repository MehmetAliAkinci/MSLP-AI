"""Simulate single, bounded drive intents. This module has no device interface."""
import math
import re

from .motion import advance

ACTIONS = ("forward", "backward", "left", "right", "stop", "unsupported")
ALIASES = {
    "forward": {"forward", "move forward", "start", "start motion", "start action", "go forward", "go front"},
    "backward": {"back", "backward", "backwards", "reverse", "go back", "go backward", "go backwards",
                 "move back", "move backward", "move backwards"},
    "left": {"left", "turn left", "rotate left"},
    "right": {"right", "turn right", "rotate right"},
    "stop": {"stop", "stop motion", "halt", "stop action"},
}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["intent"],
          "properties": {"intent": {"type": "string", "enum": list(ACTIONS)}}}
PROMPT = (
    "Classify a single operator request for a robot drive simulator. Use forward, backward, left, right, or stop. "
    "For compound, conditional, negative, conflicting or ambiguous requests use unsupported. "
    "Only classify the intent. Return the intent in JSON."
)
TRACK_M = .4
SPEED_M_S = .2


def known_intent(text):
    normalized = re.sub(r"\s+", " ", text.strip().lower().rstrip(".!?"))
    return next((action for action, words in ALIASES.items() if normalized in words), None)


class DrivePreview:
    def __init__(self):
        self.pose = (0., 0., 0.)
        self.trace = [self.pose]
        self.last = None

    def step(self, intent, source, prompt):
        if intent not in ACTIONS:
            raise ValueError("Unsupported intent")
        if intent in ("forward", "backward"):
            speed = SPEED_M_S if intent == "forward" else -SPEED_M_S
            self.pose = advance(self.pose, speed, speed, TRACK_M, 1.)
        elif intent in ("left", "right"):
            speed = SPEED_M_S if intent == "left" else -SPEED_M_S
            self.pose = advance(self.pose, -speed, speed, TRACK_M, math.pi / 4)
        if intent in ("forward", "backward", "left", "right"):
            self.trace = [*self.trace[-63:], self.pose]
        self.last = {"intent": intent, "via": source, "prompt": prompt}

    def snapshot(self):
        return {"pose": self.pose, "trace": self.trace, "last": self.last}
