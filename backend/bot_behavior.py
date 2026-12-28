"""Shared behavior for any selected bot. Classify only the human's current text."""
import json
from pathlib import Path
import re


_PATH = Path(__file__).resolve().parents[1] / "integrations/rakazo/bot-behavior.json"
_SPEC = json.loads(_PATH.read_text(encoding="utf-8"))
_RULES = {key: re.compile(value, re.I) for key, value in _SPEC["rules"].items()}
CORE = "\n".join(_SPEC["core"])
REVIEW = _SPEC["review"]
PROMPT = _SPEC["prompt"]
PROMPT_OUTPUT = _SPEC["promptOutput"]


def draft_instruction(text):
    """A prompt about an action doesn't authorize that action."""
    text = " ".join(text.split()).replace("’", "'")
    if _RULES["additionalAction"].search(text):
        return ""
    for kind in ("prompt", "plan"):
        if _RULES[kind].search(text):
            return _SPEC[kind]
    return ""


def browser_build(text):
    return (_RULES["webBuild"].search(text) is not None
            and _RULES["action"].search(text) is not None
            and not _RULES["advice"].search(text))
