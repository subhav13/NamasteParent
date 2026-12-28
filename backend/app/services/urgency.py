"""The dashboard's urgency rules, applied before free narrative is withheld."""

import json
from collections.abc import Iterator
from enum import IntEnum
from pathlib import Path

import regex

_RULES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_URGENT, _DENIED, _EVENT, _UNCERTAIN, _LIST_START, _JOIN, _NOUN = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("urgent", "denied", "event", "uncertain", "listStart", "coordination", "nounGroup")
)


_NEGATIVE_REPORT, _AUXILIARY, _CHANGE, _UNCLEAR, _LIST_END = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("negativeReport", "auxiliary", "change", "unclearClause", "listEnd")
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


_ACTIVE, _FRAME, _BOUNDARY, _COMPLEMENT = (
    regex.compile(_RULES[key], regex.I | regex.ASCII)
    for key in ("activeDenial", "reportFrame", "boundary", "complement")
)


class Disposition(IntEnum):
    NO_SIGNAL = 0
    FOLLOW_UP = 1
    URGENT = 2


def _noun(group: str) -> bool:
    if not _NOUN.fullmatch(group) or _EVENT.match(group) or _UNCLEAR.search(group):
        return False
    # A modifier inside a recognized symptom is not an independent predicate.
    return bool(_URGENT.fullmatch(group)) or not any(
        _CHANGE.fullmatch(w) or _AUXILIARY.fullmatch(w) for w in group.split()
    )


def _reports(text: str) -> Iterator[tuple[int, int, Disposition]]:
    """Resolve the whole subject before inspecting any one member of a report."""
    for denial in _ACTIVE.finditer(text):
        clause = _BOUNDARY.split(text[denial.end():denial.end() + 256], maxsplit=1)[0]
        groups = _JOIN.split(clause.strip().rstrip(","))
        if len(groups) <= 7 and all(_noun(group) for group in groups):
            yield denial.end(), denial.end() + len(clause), Disposition.NO_SIGNAL

    for frame in _FRAME.finditer(text):
        prefix = _BOUNDARY.split(text[max(0, frame.start() - 256):frame.start()])[-1]
        subjects = _LIST_START.split(prefix)
        nouns = subjects[-1].strip()
        groups = _JOIN.split(nouns)
        if not nouns or len(groups) > 7 or not all(_noun(group) for group in groups):
            continue
        negated = bool({"not", "never"}.intersection(frame.group().lower().split()))
        if not negated and len(subjects) == 1:
            continue
        start = frame.start() - len(subjects[-1].lstrip())
        end = start + len(nouns)
        # A complement can assert a new state about the final subject.
        tail = _BOUNDARY.split(text[frame.end():frame.end() + 128], maxsplit=1)[0]
        complement = _COMPLEMENT.match(tail)
        if complement:
            last = end - len(groups[-1])
            yield start, last, Disposition.NO_SIGNAL
            affirmative = not negated and _CHANGE.fullmatch(complement[1]) and not _UNCLEAR.search(tail)
            yield last, end, Disposition.URGENT if affirmative else Disposition.FOLLOW_UP
        else:
            yield start, end, Disposition.NO_SIGNAL


def without_denied_reports(text: str) -> str:
    """The protected note must exclude exactly the same denied subjects."""
    for start, end, status in reversed(list(_reports(text))):
        if status == Disposition.NO_SIGNAL:
            text = text[:start] + " " * (end - start) + text[end:]
    return text


def disposition(text: str) -> Disposition:
    result = Disposition.NO_SIGNAL
    reports = list(_reports(text))
    for found in _URGENT.finditer(text):
        scoped = next((status for start, end, status in reports if start <= found.start() < end), None)
        if scoped is not None:
            if scoped == Disposition.URGENT:
                return scoped
            result = max(result, scoped)
            continue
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
        clause = _JOIN.split(_BOUNDARY.split(tail, maxsplit=1)[0], maxsplit=1)[0]
        predicate = next((w for w in clause.split() if not _AUXILIARY.fullmatch(w)), "")
        if not coordinated or (_CHANGE.fullmatch(predicate) and not _UNCLEAR.search(clause)):
            return Disposition.URGENT
        result = Disposition.FOLLOW_UP
    return result


def urgent_signal(text: str) -> bool:
    return disposition(text) == Disposition.URGENT
