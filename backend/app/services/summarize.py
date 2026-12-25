"""Turn a call transcript into the family's check-in report."""

from pydantic import Field

from app import languages
from app.schemas import HealthReport
from app.services.llm_json import generate_json

_MEALS = ("breakfast", "lunch", "dinner", "snacks")
_ALIASES = {
    "medicine": "medicines",
    "medication": "medicines",
    "medications": "medicines",
    "meds": "medicines",
    "supplement": "medicines",
    "supplements": "medicines",
    "walking": "activity",
    "walk": "activity",
    "exercise": "activity",
    "workout": "activity",
    "hydration": "activity",
    "water": "activity",
    "snack": "snacks",
}


class HealthSummarySchema(HealthReport):
    explicit_recording_refusal: bool = Field(
        False, description="True only if the parent explicitly asked not to be recorded"
    )


SYSTEM_PROMPT = """You extract a health check-in report from a phone call transcript.
"Assistant" is the AI caller. "User" is the parent being checked on. The conversation is
usually in the call language named below, mixed with English words. Record only what the
parent actually said; never guess.

Rules:
- Write every field in English, whatever language was spoken: the family's trends and
  warnings read these words. Write names of people, foods and medicines in Latin letters.
- summary: two factual, warm sentences about the parent, written for their child. Refer to
  the parent by name, never address the child as "you", no filler.
- Medicines and supplements both count as medicines. Confirmations such as "haan li thi",
  "le li" or "done" mean taken; "bhool gaya", "baad mein lunga" or "raat ko lunga" mean
  pending. Read the same meanings in whichever language the parent speaks. If the assistant
  names a medicine and the parent agrees, record that name.
- medicine_status: taken (all discussed were taken), pending (something is forgotten or for
  later), partial (some taken, some pending), missed (refused or skipped), unknown (not
  discussed).
- Meal item lists hold food eaten TODAY only. Put evening tea and snacks in snacks_items. Put
  a meal the parent says they did not eat in skipped_meals.
- Normalise spoken spellings of medicine names ("B-twelve" is B12).
- A medicine that is not in the known medical context also goes in concerns.
- mobility_issues, fluid_intake_mentioned, social_isolation_check: only if the parent brought
  them up (dizziness, falls, joint pain, water, being alone or having company).
- Use "Unknown" or an empty list for anything not discussed or unintelligible. A bare "no"
  without clear context is not a negative report. If the parent is clearly doing well, mood
  must say so.
- explicit_recording_refusal: true only for a clear objection to being recorded, such as
  "record mat karo" or "please don't record"."""


def apply_accepted_metrics(report: HealthReport, accepted: dict[str, dict]) -> HealthReport:
    """Fill what extraction left unknown with answers confirmed during the live call."""
    for name, metric in (accepted or {}).items():
        key = _ALIASES.get(name.lower(), name.lower())
        status = str(metric.get("status") or "").lower()
        details = str(metric.get("details") or "").strip()
        confirmed = status in ("confirmed", "done", "taken")
        if key in _MEALS:
            items = getattr(report, f"{key}_items")
            if not items and key not in report.skipped_meals:
                if confirmed:
                    items.append(details or "eaten")
                elif status == "skipped":
                    report.skipped_meals.append(key)
        elif key == "medicines" and report.medicine_status == "unknown":
            if confirmed:
                report.medicine_status = "taken"
            elif status in ("pending", "missed", "skipped"):
                report.medicine_status = "pending" if status == "pending" else "missed"
        elif confirmed and details:
            field = {"mood": "mood", "sleep": "sleep", "activity": "hydration_activity"}.get(key)
            if field and getattr(report, field) == "Unknown":
                setattr(report, field, details)
    return report


def _derive_medicine_status(report: HealthReport) -> None:
    if report.medicine_status != "unknown":
        return
    if report.medicines_taken and report.medicines_pending:
        report.medicine_status = "partial"
    elif report.medicines_taken:
        report.medicine_status = "taken"
    elif report.medicines_pending:
        report.medicine_status = "pending"


async def summarize_transcript(
    transcript: str,
    *,
    parent_name: str,
    child_name: str,
    medical_context: str,
    accepted_metrics: dict[str, dict],
    language: str | None = None,
) -> HealthSummarySchema:
    spoken_in = languages.CALL_LANGUAGES[languages.call_language(language)].name
    prompt = (
        f"Call language: {spoken_in}\n"
        f"Parent: {parent_name}\nChild: {child_name or 'their child'}\n"
        f"Known medical context: {medical_context or 'none provided'}\n\n"
        f"Transcript:\n{transcript}"
    )
    report = await generate_json(SYSTEM_PROMPT, prompt, HealthSummarySchema)
    apply_accepted_metrics(report, accepted_metrics)
    _derive_medicine_status(report)
    return report
