"""The dashboard's urgency rules, applied before free narrative is withheld."""

import json
from pathlib import Path

import regex

_RULES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_URGENT, _DENIED, _CONTINUED = (
    regex.compile(_RULES[key], regex.I | regex.ASCII) for key in ("urgent", "denied", "continued")
)


def urgent_signal(text: str) -> bool:
    """Keep negation across a coordinated list, never across an unrelated clause."""
    denied_until = None
    for found in _URGENT.finditer(text):
        continued = denied_until is not None and _CONTINUED.search(text[denied_until:found.start()])
        if not continued and not _DENIED.search(text[:found.start()]):
            return True
        denied_until = found.end()
    return False
