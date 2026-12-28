"""Daily scores and coverage for the health trends."""

from datetime import datetime

from app import database
from app.logger import logger
from app.schemas import HealthReport
from app.services import doses
from app.services.call_plan import MEALS, not_yet_due, takes_medicines
from app.utils.scheduling import metrics_date, to_local, utc_now

_MEALS = tuple(meal.name for meal in MEALS)
_HIGH_RISK = ("urgent follow-up", "low blood sugar", "fall", "dizziness", "breathing", "chest", "severe", "missed critical medicine")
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
    """1 for taken, 0 for not, 0.5 for some of each, None while it is not known."""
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
    elif any(a.answer == doses.NOT_VERIFIED for a in report.medicine_answers):
        result["pending"].append("Medicines asked, not verified")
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

    unverified = "Medicines asked, not verified" in coverage.get("pending", [])
    if score < 30:
        coverage_label, state = "Low coverage", "insufficient"
    else:
        coverage_label = "Partial update" if unverified or coverage.get("missing") else "Complete for now"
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

    # The newer call wins about a dose, and the medicine fields follow from what is left.
    after = new.model_dump()
    answers = doses.newer_wins(doses.answers_of(old), doses.answers_of(after))
    if answers:
        heard = doses.unexplained(after) or doses.unexplained(old)
        status, taken, pending = doses.tally(answers, heard)
        merged.update(medicine_status=status, medicines_taken=taken, medicines_pending=pending)
    elif merged["medicine_status"] == "unknown":
        merged["medicine_status"] = old.get("medicine_status") or "unknown"
    merged["medicine_answers"] = doses.newer_wins(
        old.get("medicine_answers") or [], after["medicine_answers"]
    )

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


async def _saved_day(parent_id: str, day: str) -> dict | None:
    existing = await database.execute(
        database.table("parent_daily_metrics")
        .select("raw_report, coverage_report, vitality_score")
        .eq("parent_id", parent_id)
        .eq("date", day)
    )
    return existing.data[0] if existing.data else None


async def _save_day(parent: dict, day: str, report: HealthReport, not_due: set[str]) -> None:
    coverage = build_coverage(report, takes_medications=takes_medicines(parent), not_due=not_due)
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


async def _amend_day(parent: dict, day: str, late: HealthReport) -> None:
    """A later call's answers about the medicines of a day gone by. Nothing else of it changes."""
    row = await _saved_day(parent["id"], day)
    if row is None:  # no call that day: its medicines are all that is known of it
        await _save_day(parent, day, late, set())
        return
    old = HealthReport(**(row.get("raw_report") or {}))
    merged = merge_reports(old.model_dump(mode="json"), late)
    report = old.model_copy(
        update={
            field: getattr(merged, field)
            for field in ("medicine_status", "medicines_taken", "medicines_pending", "medicine_answers")
        }
    )
    if row.get("vitality_score") is not None:
        report = report.model_copy(update={"vitality_score": vitality_score(report)})
    not_due = {topic.lower() for topic in (row.get("coverage_report") or {}).get("not_due", [])}
    await _save_day(parent, day, report, not_due - {"medicines"})


async def process_call_report(
    parent: dict, report: HealthReport, called_at: datetime | None = None
) -> None:
    """Upsert the metrics row of the day of the call, and of each earlier day whose dose it
    answers. Failures are logged, never raised."""
    try:
        now = called_at or utc_now()
        tz_name = parent.get("timezone")
        day = metrics_date(tz_name, now)
        parts = doses.by_day(report, day)
        report = parts.pop(day)
        if existing := await _saved_day(parent["id"], day):
            report = merge_reports(existing.get("raw_report") or {}, report)
        report = report.model_copy(update={"vitality_score": vitality_score(report)})
        await _save_day(parent, day, report, not_yet_due(to_local(now, tz_name)))
        for earlier, late in parts.items():
            await _amend_day(parent, earlier, late)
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
