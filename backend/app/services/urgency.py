"""Bounded English note evidence. Keep the dashboard resolver in behavioral parity."""

import json
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from pathlib import Path

import regex

_SPEC = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_RX = {k: regex.compile(v, regex.I | regex.ASCII) for k, v in _SPEC.items() if isinstance(v, str)}
_LIMIT = _SPEC["bounds"]
Span = tuple[int, int]


class Disposition(IntEnum):
    NO_SIGNAL = 0
    FOLLOW_UP = 1
    URGENT = 2


class Assertion(StrEnum):
    ASSERTED = "ASSERTED"
    DENIED = "DENIED"
    UNCERTAIN = "UNCERTAIN"
    NON_ASSERTED = "NON_ASSERTED"
    UNKNOWN = "UNKNOWN"


class Role(StrEnum):
    SHARED = "shared"
    OBJECT = "object"
    EVENT = "event"
    UNRESOLVED = "unresolved"


class Polarity(StrEnum):
    YES = "affirmative"
    NO = "negative"
    NONE = "unspecified"


@dataclass(frozen=True)
class Evidence:
    span: Span
    subject: Span
    role: Role
    subjectPolarity: Polarity
    reportPolarity: Polarity
    assertion: Assertion
    urgentCandidate: bool

    @property
    def disposition(self) -> Disposition:
        if self.assertion in (Assertion.UNKNOWN, Assertion.UNCERTAIN):
            return Disposition.FOLLOW_UP
        if self.assertion == Assertion.ASSERTED:
            return Disposition.URGENT if self.urgentCandidate else Disposition.FOLLOW_UP
        return Disposition.NO_SIGNAL


@dataclass(frozen=True)
class Analysis:
    evidence: tuple[Evidence, ...]

    @property
    def disposition(self) -> Disposition:
        return max((item.disposition for item in self.evidence), default=Disposition.NO_SIGNAL)

    @property
    def denied(self) -> tuple[Span, ...]:
        return tuple(item.span for item in self.evidence if item.assertion == Assertion.DENIED)

    def masked(self, text: str) -> str:
        for start, end in reversed(self.denied):
            text = text[:start] + " " * (end - start) + text[end:]
        return text


def _parts(text: str, separator: str):
    start = 0
    for match in _RX[separator].finditer(text):
        yield start, text[start:match.start()]
        start = match.end()
    yield start, text[start:]


def _noun(words: str) -> bool:
    if _RX["excludedHead"].match(words) or not _RX["nounGroup"].fullmatch(words) or _RX["event"].match(words):
        return False
    # Recognize the head before classifying an adjective as a predicate.
    if _RX["urgent"].fullmatch(words):
        return True
    tokens = words.split()
    return all(not _RX["auxiliary"].match(w) and (
        not _RX["change"].match(w) or (i < len(tokens) - 1 and _RX["modifier"].match(w))
    ) for i, w in enumerate(tokens))


@dataclass(frozen=True)
class Member:
    start: int
    text: str
    owner: str
    noun: str
    frame: str
    tail: str
    uncertain_owner: bool
    finite_head: bool
    missing_predicate: bool
    question: bool

    @property
    def end(self) -> int:
        return self.start + len(self.noun)


def _member(offset: int, text: str) -> Member:
    # Bind negation to a possession predicate before sharing its objects.
    # A negative word inside an emergency expression belongs to the head.
    marker = _RX["owner"].search(text)
    for verb in _RX["possession"].finditer(text):
        if _RX["negator"].search(text[:verb.start()]):
            if not marker or verb.start() < marker.start():
                marker = verb
            break
    if marker and (_RX["urgent"].search(text[:marker.start()]) or _RX["pain"].search(text[:marker.start()])
                   or _RX["excludedHead"].match(text[marker.end():])):
        marker = None
    cut = marker.end() if marker else 0
    body = text[cut:].lstrip()
    # Only material before the symptom can introduce its own finite clause.
    # An auxiliary following a noun may instead belong to the entire list.
    head = _RX["urgent"].search(body) or _RX["pain"].search(body)
    prefix = body[:head.start()] if head else body
    finite = bool(head and _RX["finiteHead"].search(prefix))
    # The predicate stays in scope for modality even when the object
    # starts after a negative marker.
    governing = text[:len(text) - len(body) + len(prefix)]
    question = bool(_RX["question"].search(governing))
    uncertain = question or bool(_RX["doubt"].search(governing))
    missing = bool(head and _RX["subject"].match(prefix) and not finite and not _RX["finite"].match(head[0]))
    frame = _RX["reportFrame"].search(body)
    # A leading verb governs an object, not a preceding list.
    if frame and (not frame.start() or _RX["independent"].match(body)):
        frame = None
    return Member(offset + len(text) - len(body), body, marker[0] if marker else "",
                  (body[:frame.start()] if frame else body).rstrip(),
                  frame[0] if frame else "", body[frame.end():] if frame else "", uncertain, finite, missing, question)


def _resolve(group: list[Member], index: int, hit: regex.Match, urgent: bool) -> Evidence:
    first, last, member = group[0], group[-1], group[index]
    start, end = member.start + hit.start(), member.start + hit.end()
    span = start, end
    if not urgent and hit[0].lower() == "fell":
        # Excluded by the existing fall expression (measurements, sleep, etc.).
        return Evidence(span, span, Role.UNRESOLVED, Polarity.NONE, Polarity.NONE,
                        Assertion.NON_ASSERTED, False)

    before = member.text[:hit.start()]
    after = member.noun[hit.end():].strip()
    predicate = next((w for w in after.split() if not _RX["auxiliary"].match(w)), "")
    change = bool(_RX["change"].match(predicate))
    event = bool(_RX["event"].match(member.text[hit.start():]) or (urgent and _RX["finite"].match(hit[0])))
    active = bool(_RX["activeDenial"].match(first.owner))
    obj = active or bool(_RX["objectDenial"].match(first.owner) or _RX["possession"].match(first.owner))
    complement = _RX["complement"].match(last.tail)
    state = bool(complement and _RX["change"].match(complement[1]))
    negative_frame = bool(_RX["negation"].search(last.frame))
    # Only a separately owned predicate can end a denial. A complement of
    # "No X or Y was reported" belongs to the entire negative subject.
    independent = bool(index and (event or change or (obj and member is last and state)))
    direct = bool(_RX["denied"].search(before))
    subject = first.start, max(end, last.end)
    if independent or change or event or len(group) == 1:
        verb = _RX["subjectVerb"].search(before)
        subject = (member.start + verb.end() if verb else member.start, end)
    if index == 0 and len(group) > 1 and obj and state:
        subject = first.start, group[-2].end
    report = Polarity.NO if negative_frame or (active and not independent) else (
        Polarity.YES if last.frame else Polarity.NONE)
    negative = direct or (bool(first.owner) and not active and not independent)
    doubt = bool(first.uncertain_owner or _RX["uncertain"].search(before)
                 or _RX["doubt"].search(" ".join((after, last.frame, last.tail))))
    outside = (len(group) > _LIMIT["members"] or last.end - first.start > _LIMIT["subject"]
               or len(last.tail) > _LIMIT["tail"])
    # A reported symptom can itself be the complement of a finite clause.
    inside_complement = member is last and hit.start() >= len(last.noun) + len(last.frame)
    unresolved_negation = (member.finite_head and not direct and not negative_frame
                           and _RX["negation"].search(before))
    # Possession can deny a noun it governs, never an unparsed remainder.
    unowned = (negative and not direct and _RX["possession"].match(first.owner)
               and not _noun(member.text[:hit.end()]))
    incomplete = bool(unowned or unresolved_negation or (complement and not state and not inside_complement)
                      or (index and member.missing_predicate)
                      or (index and first.owner and after and not independent)
                      or (change and _RX["negation"].search(after)))
    facts = {
        "doubt": doubt, "outsideBounds": outside, "negativeReport": report == Polarity.NO,
        "negativeSubject": negative, "incomplete": incomplete,
        "positive": independent or bool(last.frame) or not first.owner, "unresolved": True,
    }
    assertion = next(Assertion(value) for key, value in _SPEC["decisions"] if facts[key])
    role = Role.OBJECT if obj else Role.SHARED
    if independent or event or change or member.finite_head:
        role = Role.EVENT
    if _RX["independent"].match(before):
        role = Role.OBJECT
    polarity = Polarity.NO if negative else Polarity.YES if not active or independent else Polarity.NONE
    if assertion in (Assertion.UNKNOWN, Assertion.UNCERTAIN):
        role = Role.UNRESOLVED
    return Evidence(span, subject, role, polarity, report, assertion, urgent)


def _new_event(member: Member) -> bool:
    """A finite event cannot share the preceding noun group's report."""
    if member.finite_head or _RX["independent"].match(member.text):
        return True
    hit = _RX["urgent"].search(member.noun)
    if not hit:
        return False
    after = member.noun[hit.end():].split()
    predicate = next((word for word in after if not _RX["auxiliary"].match(word)), "")
    return bool(_RX["event"].match(member.noun[hit.start():]) or _RX["finite"].match(hit[0])
                or _RX["change"].match(predicate))


def _nominal_clause(member: Member) -> Member:
    """A noun can own a finite predicate. A fragment cannot assert an event."""
    if member.owner or member.frame or member.finite_head or _RX["subject"].match(member.text):
        return member
    hit = _RX["urgent"].search(member.noun) or _RX["pain"].search(member.noun)
    if not hit:
        # The next alternative may contain the first recognized symptom.
        return replace(member, uncertain_owner=member.uncertain_owner or not _RX["finiteHead"].search(member.text))
    if _RX["event"].match(hit[0]) or _RX["finite"].match(hit[0]):
        return member
    subject = member.noun[:hit.end()]
    tail = member.noun[hit.end():].strip()
    words = tail.split()
    predicate = next((w for w in words if not _RX["auxiliary"].match(w)), "")
    finite = bool(_RX["finiteChange"].match(predicate) or (words and _RX["finiteHead"].fullmatch(words[0])))
    if _noun(subject) and finite and _RX["change"].match(predicate) and not _RX["negation"].search(tail):
        return member
    return replace(member, uncertain_owner=True)


def _members(clause: str, offset: int):
    """A coordinated object list is local to one predicate scope."""
    for boundary, scope in _parts(clause, "subordinator"):
        for relative, text in _parts(scope, "coordination"):
            pos = boundary + relative
            nested = boundary > 0 and relative == 0
            start = 0
            if _RX["possession"].search(text):
                object_start = None
                for token in regex.finditer(r"\S+", text):
                    at = token.start()
                    if _RX["possession"].match(text, at):
                        object_start = token.end()
                    if (object_start is None or not _RX["subject"].match(token[0])
                            or not text[object_start:at].strip()):
                        continue
                    part = _member(offset + pos + start, text[start:at].rstrip())
                    yield pos + start, _nominal_clause(part) if nested else part, nested
                    start, nested, object_start = at, True, None
            part = _member(offset + pos + start, text[start:])
            yield pos + start, _nominal_clause(part) if nested else part, nested


def _groups(clause: str, offset: int):
    group: list[Member] = []
    end = 0
    for pos, member, nested in _members(clause, offset):
        if nested and group:
            # A pronoun alone establishes neither a denial nor a positive.
            if group[0].question or (member.missing_predicate and not _new_event(member)):
                member = replace(member, uncertain_owner=True, question=group[0].question or member.question)
            yield group
            group = []
        # A predicate offered as an alternative under the same uncertain
        # subject is not an independently asserted event.
        choice = _RX["alternative"].search(clause[end:pos])
        alternative = choice and not _RX["subject"].match(member.text)
        if group and group[0].question and choice and (not alternative or member.owner or group[-1].frame):
            # A new subject may own its predicate without escaping the
            # outer question. Keep local polarity and inherit only doubt.
            member = replace(member, uncertain_owner=True, question=True)
        end = member.start - offset + len(member.text)
        # Alternatives share the governing uncertainty, even when its
        # introductory clause is longer than a bare noun. A finite clause
        # starts a new group before any polarity is propagated.
        if group and (member.owner or group[-1].frame
                      or (_new_event(member) and not (alternative and group[0].uncertain_owner))
                      or (not group[0].uncertain_owner and not _noun(group[-1].noun))):
            yield group
            group = []
        group.append(member)
    if group:
        yield group


def analyze(text: str) -> Analysis:
    evidence = []
    for offset, clause in _parts(text, "boundary"):
        for group in _groups(clause, offset):
            for index, member in enumerate(group):
                urgent = list(_RX["urgent"].finditer(member.text))
                hits = [(hit, True) for hit in urgent]
                hits.extend((pain, False) for pain in _RX["pain"].finditer(member.text)
                            if not any(hit.start() <= pain.start() < hit.end() for hit in urgent))
                for hit, candidate in sorted(hits, key=lambda pair: pair[0].start()):
                    evidence.append(_resolve(group, index, hit, candidate))
    return Analysis(tuple(evidence))


def without_denied_reports(text: str) -> str:
    return analyze(text).masked(text)


def disposition(text: str) -> Disposition:
    return analyze(text).disposition


def urgent_signal(text: str) -> bool:
    return disposition(text) == Disposition.URGENT
