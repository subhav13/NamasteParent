"""What the answers about medicines add up to. This is the one place that decides it.

The status it gives is what the chart, the vitality score, the coverage and the family's headline
all read, so they cannot disagree about a forgotten dose.
"""

# The parent did not take it and is not about to: forgetting is as much a miss as refusing.
_MISSED = {"forgot it", "refused it"}
_NOT_YET = {"forgot it", "will take it later"}
_ANY_DOSE = "not said"


def tally(answers: list[dict]) -> tuple[str, list[str], list[str]]:
    """The status, the medicines taken and those still to take, from one answer per dose.

    A medicine counts as taken only if every dose of it was. "Will take it later" alone is
    "pending": nothing is known to be missed yet.
    """
    by_name: dict[str, set[str]] = {}
    for given in answers:
        by_name.setdefault(given["name"], set()).add(given["answer"])
    taken = [name for name, said in by_name.items() if said == {"took it"}]
    pending = [name for name, said in by_name.items() if said & _NOT_YET]
    said = set().union(*by_name.values())
    if not said:
        status = "unknown"
    elif "took it" in said:
        status = "taken" if said == {"took it"} else "partial"
    else:
        status = "missed" if said & _MISSED else "pending"
    return status, taken, pending


def newer_wins(older: list[dict], newer: list[dict]) -> list[dict]:
    """Two calls' answers as one. A newer answer replaces an older one about the same dose.

    Where either call did not say which dose it meant, it is taken to be the same one.
    """

    def replaced(old: dict) -> bool:
        return any(
            old["name"].casefold() == new["name"].casefold()
            and (old["dose"] == new["dose"] or _ANY_DOSE in (old["dose"], new["dose"]))
            for new in newer
        )

    return [old for old in older if not replaced(old)] + newer


def answers_of(report: dict) -> list[dict]:
    """A saved report's answers, with one for each medicine it only lists as taken or pending."""
    given = list(report.get("medicine_answers") or [])
    named = {answer["name"].casefold() for answer in given}
    for field, answer in (("medicines_taken", "took it"), ("medicines_pending", "will take it later")):
        given += [
            {"name": name, "dose": _ANY_DOSE, "answer": answer}
            for name in report.get(field) or []
            if name.casefold() not in named
        ]
    return given
