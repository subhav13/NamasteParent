"""The dashboard's urgency rules, applied before free narrative is withheld."""

import json
from enum import IntEnum
from pathlib import Path

import regex

_RULES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_URGENT, _DENIED, _EVENT, _UNCERTAIN, _LIST_START, _JOIN, _NOUN = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("urgent", "denied", "event", "uncertain", "listStart", "coordination", "nounGroup")
)


_PREDICATE, _UNCLEAR, _LIST_END = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("predicate", "unclearClause", "listEnd")
)


def _in_denied_list(before: str) -> bool:
    """A list can include ordinary nouns. An independent event ends its scope."""
    tail = _LIST_START.split(before[-256:])
    if len(tail) < 2:
        return False
    groups = _JOIN.split(tail[-1])
    return (2 <= len(groups) <= 7 and not groups[-1]
            and all(_NOUN.fullmatch(group) and not _EVENT.match(group) for group in groups[:-1]))


class Disposition(IntEnum):
    NO_SIGNAL = 0
    FOLLOW_UP = 1
    URGENT = 2


def disposition(text: str) -> Disposition:
    result = Disposition.NO_SIGNAL
    for found in _URGENT.finditer(text):
        before = text[:found.start()]
        if _UNCERTAIN.search(before):
            result = Disposition.FOLLOW_UP
            continue
        # A finite verb starts a new event, even after a denied list of symptoms.
        if _DENIED.search(before):
            continue
        if not _in_denied_list(before) or _EVENT.match(text[found.start():]):
            return Disposition.URGENT
        # A coordinated noun may itself be the subject of a new clause.
        # Only a bare list item inherits the denial without qualification.
        tail = text[found.end():found.end() + 128]
        if not _LIST_END.match(tail):
            clause = _JOIN.split(regex.split(r"[.;:!?]", tail, maxsplit=1)[0], maxsplit=1)[0]
            if _PREDICATE.match(clause) and not _UNCLEAR.search(clause):
                return Disposition.URGENT
            result = Disposition.FOLLOW_UP
    return result


def urgent_signal(text: str) -> bool:
    return disposition(text) == Disposition.URGENT
