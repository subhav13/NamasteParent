"""Daily scores and coverage for the health trends."""

from datetime import datetime

from app import database
from app.logger import logger
from app.schemas import HealthReport
from app.services.call_plan import MEALS, not_yet_due, takes_medicines
from app.utils.scheduling import metrics_date, to_local, utc_now

_MEALS = tuple(meal.name for meal in MEALS)
_HIGH_RISK = ("fall", "dizziness", "breathing", "chest", "severe", "missed critical medicine")
_MERGED_LISTS = (
    "breakfast_items",
    "lunch_items",
    "dinner_items",
    "snacks_items",
    "skipped_meals",
    "concerns",
    "mobility_issues",
    "medicines_taken",
    "medicines_pending",
)
_EMPTY = (None, 0, "", "Unknown")


def nutrition_score(report: HealthReport) -> int | None:
    skipped = {m.lower() for m in report.skipped_meals}
    eaten = [bool(getattr(report, f"{m}_items")) and m not in skipped for m in _MEALS]
    discussed = any(getattr(report, f"{m}_items") or m in skipped for m in _MEALS)
    return sum(eaten) if discussed else None


def medication_score(report: HealthReport) -> float | None:
    """1 for taken, 0 for not, 0.5 for some of each, None while it is not known.

    A dose the parent says they forgot is known: it is not left blank as "pending".
    """
    answers = {given.answer for given in report.medicine_answers}
    if "forgot it" in answers:
        return 0.5 if "took it" in answers or report.medicines_taken else 0.0
    return {"taken": 1.0, "partial": 0.5, "missed": 0.0}.get(report.medicine_status)


def vitality_score(report: HealthReport) -> int:
    """0-100: deductions for missed medicines, skipped meals, low mood or sleep and concerns."""
    score = 100
    score -= {"missed": 30, "partial": 15}.get(report.medicine_status, 0)
    score -= min(len(report.skipped_meals) * 10, 25)
    score -= 15 if 0 < report.mood_score <= 2 else 0
    score -= 10 if 0 < report.sleep_score <= 2 else 0
    score -= 20 if report.mobility_issues else 0
    score -= min(len(report.concerns) * 5, 20)
    return max(0, score)


def build_coverage(
    report: HealthReport, *, takes_medications: bool = False, not_due: set[str] = frozenset()
) -> dict:
    """What is known, missing, pending or worrying in a report."""
    result: dict[str, list[str]] = {
        key: [] for key in ("known_today", "missing", "pending", "red_flags", "not_due")
    }
    skipped = {m.lower() for m in report.skipped_meals}

    def absent(topic: str) -> None:
        result["not_due" if topic in not_due else "missing"].append(topic.capitalize())

    for meal in _MEALS:
        if getattr(report, f"{meal}_items"):
            result["known_today"].append(f"{meal.capitalize()} confirmed")
        elif meal in skipped:
            result["known_today"].append(f"{meal.capitalize()} skipped")
        else:
            absent(meal)

    status = report.medicine_status
    if status == "taken":
        result["known_today"].append("Medicine taken")
    elif status == "partial":
        result["known_today"].append("Medicine partially taken")
        result["red_flags"].append("Missed some medicine")
    elif status == "missed":
        result["red_flags"].append("Missed critical medicine")
    elif status == "pending":
        result["pending"].append("Medicine pending")
    elif takes_medications or report.medicines_taken or report.medicines_pending:
        absent("medicines")

    for label, score, flag in (
        ("Mood", report.mood_score, "Low mood"),
        ("Sleep", report.sleep_score, "Low sleep quality"),
    ):
        if score <= 0:
            result["missing"].append(label)
        elif score <= 2:
            result["red_flags"].append(flag)

    result["red_flags"] += report.concerns + report.mobility_issues
    return result


def assess(coverage: dict, score: int | None = None) -> dict:
    """Headline labels for a day's coverage."""
    covered = len(coverage.get("known_today", [])) + len(coverage.get("pending", []))
    due = covered + len(coverage.get("missing", []))
    if score is None:
        score = round(covered / due * 100) if due else 0
    red_flags = coverage.get("red_flags", [])

    if score < 30:
        coverage_label, state = "Low coverage", "insufficient"
    else:
        coverage_label = "Partial update" if coverage.get("missing") else "Complete for now"
        complete = not any(coverage.get(k) for k in ("missing", "not_due", "pending"))
        state = "final" if complete else "partial"

    if any(word in flag.lower() for flag in red_flags for word in _HIGH_RISK):
        risk, label = "high", "Needs follow-up"
    elif score < 30 or (len(coverage.get("missing", [])) >= 3 and not red_flags):
        risk, label = "unknown", "Not enough information yet"
    elif red_flags:
        risk, label = "medium", "Some concerns noted"
    else:
        risk, label = "low", "No red flags mentioned"

    return {
        "coverage_score": score,
        "coverage_label": coverage_label,
        "report_state": state,
        "risk_level": risk,
        "health_label": label,
    }


def merge_reports(old: dict, new: HealthReport) -> HealthReport:
    """Combine two calls on the same day, preferring newer answers."""
    merged = new.model_dump()
    for key in _MERGED_LISTS:
        earlier = old.get(key) or []
        merged[key] = earlier + [x for x in merged[key] if x not in earlier]

    # The newer call wins: taken clears an earlier pending, and forgotten an earlier taken.
    for key, other in (("medicines_pending", "medicines_taken"), ("medicines_taken", "medicines_pending")):
        newer = {m.lower().strip() for m in getattr(new, other)}
        merged[key] = [
            m for m in merged[key] if m in getattr(new, key) or m.lower().strip() not in newer
        ]
    if merged["medicines_taken"]:
        merged["medicine_status"] = "partial" if merged["medicines_pending"] else "taken"
    elif merged["medicines_pending"]:
        # A call where one dose was taken and another forgotten stays "partial".
        merged["medicine_status"] = "partial" if new.medicine_status == "partial" else "pending"
    elif merged["medicine_status"] == "unknown":
        merged["medicine_status"] = old.get("medicine_status") or "unknown"

    # One answer per medicine and dose: the newer one wins.
    answered = {(a["name"].casefold(), a["dose"]) for a in merged["medicine_answers"]}
    merged["medicine_answers"] = [
        a
        for a in old.get("medicine_answers") or []
        if (a["name"].casefold(), a["dose"]) not in answered
    ] + merged["medicine_answers"]

    for key in (
        "mood",
        "mood_score",
        "sleep",
        "sleep_score",
        "hydration_activity",
        "fluid_intake_mentioned",
        "social_isolation_check",
    ):
        if merged[key] in _EMPTY and old.get(key) not in _EMPTY:
            merged[key] = old[key]
    return HealthReport(**merged)


async def process_call_report(
    parent: dict, report: HealthReport, called_at: datetime | None = None
) -> None:
    """Upsert the metrics row of the day of the call. Failures are logged, never raised."""
    try:
        now = called_at or utc_now()
        tz_name = parent.get("timezone")
        day = metrics_date(tz_name, now)
        existing = await database.execute(
            database.table("parent_daily_metrics")
            .select("raw_report")
            .eq("parent_id", parent["id"])
            .eq("date", day)
        )
        if existing.data:
            report = merge_reports(existing.data[0].get("raw_report") or {}, report)
        report = report.model_copy(update={"vitality_score": vitality_score(report)})

        coverage = build_coverage(
            report,
            takes_medications=takes_medicines(parent),
            not_due=not_yet_due(to_local(now, tz_name)),
        )
        summary = assess(coverage)
        await database.execute(
            database.table("parent_daily_metrics").upsert(
                {
                    "parent_id": parent["id"],
                    "date": day,
                    "mood_score": report.mood_score or None,
                    "nutrition_score": nutrition_score(report),
                    "medication_score": medication_score(report),
                    "sleep_score": report.sleep_score or None,
                    "concerns_count": len(report.concerns),
                    "vitality_score": report.vitality_score,
                    "raw_report": report.model_dump(
                        exclude={"explicit_recording_refusal"}, mode="json"
                    ),
                    "coverage_report": {**coverage, **summary},
                    "coverage_score": summary["coverage_score"],
                    "report_state": summary["report_state"],
                },
                on_conflict="parent_id,date",
            )
        )
    except Exception as e:
        logger.error(f"[Metrics] Could not save daily metrics ({type(e).__name__}).")


def mini_trend(row: dict) -> dict:
    """One day of the compact trend view, from a stored metrics row."""
    coverage = row.get("coverage_report") or build_coverage(
        HealthReport(**(row.get("raw_report") or {}))
    )
    summary = assess(coverage, row.get("coverage_score"))
    not_due = coverage.get("not_due", [])
    return {
        "date": row.get("date"),
        "report_state": row.get("report_state") or summary["report_state"],
        "coverage_score": summary["coverage_score"],
        "coverage_label": summary["coverage_label"],
        "health_label": summary["health_label"],
        "risk_level": summary["risk_level"],
        "known_today": coverage.get("known_today", []),
        "not_due": not_due,
        "upcoming": not_due,
        "upcoming_label": "Usually checked later",
        "missing": coverage.get("missing", []),
        "pending": coverage.get("pending", []),
        "red_flags": coverage.get("red_flags", []),
        "coverage_report": coverage,
    }
