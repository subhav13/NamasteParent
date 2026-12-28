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


_NEGATIVE_REPORT, _AUXILIARY, _REPORTING, _CHANGE, _UNCLEAR, _LIST_END = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("negativeReport", "auxiliary", "reporting", "change", "unclearClause", "listEnd")
)


def _denied_list_start(before: str) -> int | None:
    """A list can include ordinary nouns. An independent event ends its scope."""
    offset = max(0, len(before) - 256)
    starts = list(_LIST_START.finditer(before[offset:]))
    if not starts:
        return None
    start = offset + starts[-1].end()
    groups = _JOIN.split(before[start:])
    if (2 <= len(groups) <= 7 and not groups[-1]
            and all(_NOUN.fullmatch(group) and not _EVENT.match(group) for group in groups[:-1])):
        return start
    return None


def _predicate(tail: str) -> tuple[str, bool, str]:
    clause = _JOIN.split(regex.split(r"[.;:!?]", tail, maxsplit=1)[0], maxsplit=1)[0]
    words = clause.lower().split()
    head = next((i for i, word in enumerate(words) if not _AUXILIARY.fullmatch(word)), len(words))
    predicate = words[head] if head < len(words) else ""
    return predicate, bool({"not", "never"}.intersection(words[:head])), clause


def without_denied_reports(text: str) -> str:
    """Exclude only the denied noun span from the protected note's pain fallback."""
    for found in reversed(list(_URGENT.finditer(text))):
        before = text[:found.start()]
        predicate, negated, _ = _predicate(text[found.end():found.end() + 128])
        start = found.start()
        group = _denied_list_start(before)
        if _REPORTING.fullmatch(predicate) and group is not None:
            start = group
        elif not (_NEGATIVE_REPORT.search(before) or (_REPORTING.fullmatch(predicate) and negated)):
            continue
        text = text[:start] + " " + text[found.end():]
    return text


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
        if _DENIED.search(before) or _NEGATIVE_REPORT.search(before):
            continue
        coordinated = _denied_list_start(before) is not None
        if _EVENT.match(text[found.start():]):
            return Disposition.URGENT
        tail = text[found.end():found.end() + 128]
        if _LIST_END.match(tail):
            if coordinated:
                continue
            return Disposition.URGENT

        # An auxiliary alone says nothing about whether the symptom occurred.
        # The head determines whether this is a report about the list or a new state.
        predicate, negated, clause = _predicate(tail)
        if _REPORTING.fullmatch(predicate) and (coordinated or negated):
            continue
        if not coordinated or (_CHANGE.fullmatch(predicate) and not _UNCLEAR.search(clause)):
            return Disposition.URGENT
        result = Disposition.FOLLOW_UP
    return result


def urgent_signal(text: str) -> bool:
    return disposition(text) == Disposition.URGENT
