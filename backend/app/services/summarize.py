"""Turn a call transcript into the family's check-in report."""

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, create_model

from app import languages
from app.schemas import HealthReport, MedicineAnswer
from app.services import call_notes, doses
from app.services.urgency import Disposition, analyze, disposition
from app.services.llm_json import LLMUnavailable, generate_json

_MEALS = ("breakfast", "lunch", "dinner", "snacks")
_BLANK = ("", "none", "null", "n/a", "unknown", "not mentioned")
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


# At least one is in any two English sentences about a person, and none is a word of Hindi or
# another Indian language written in Latin letters ("the", "is" and "to" all are).
_ENGLISH_WORDS = frozenset(
    "and she he's they has had her his was were with for from of not did does feels feeling "
    "felt said says mentioned reported took slept ate well".split()
)


def _check_english(text: str) -> str:
    """Now and then the model answers in the call's language, which the family may not read."""
    letters = [c for c in text if c.isalpha()]
    foreign = sum(c.isascii() for c in letters) < len(letters) / 2
    if foreign or _ENGLISH_WORDS.isdisjoint(re.findall(r"[a-z']+", text.lower())):
        raise ValueError("The summary must be in English.")
    return text


# A summary with one of these has something for the worry list, or says there is none of it.
_PAIN_WORDS = re.compile(r"\b(pain|pains|painful|hurts?|hurting|ache[sd]?|aching|dizzy|dizziness|fell(?! asleep))\b")


def mentions_pain(summary: str) -> bool:
    return bool(_PAIN_WORDS.search(summary.lower()))


class HealthSummarySchema(HealthReport):
    # An empty summary, or one in another script, is a failed attempt, so it is tried again.
    summary: Annotated[str, AfterValidator(_check_english)] = Field(
        min_length=20, description="Two factual sentences about the parent, for the family"
    )
    explicit_recording_refusal: bool = Field(
        False, description="True only if the parent explicitly asked not to be recorded"
    )


# Asked for a number, the model nearly always left it at 0, and once gave 7 out of 5.
_GRADES = {"very poor": 1, "poor": 2, "okay": 3, "good": 4, "very good": 5, "not mentioned": 0}
Grade = Literal["very poor", "poor", "okay", "good", "very good", "not mentioned"]
_GRADED = {
    "mood_score": ("mood_grade", "How the parent's mood was, from what they said"),
    "sleep_score": ("sleep_grade", "How well the parent slept, from what they said"),
}
_MEDICINE_FIELDS = ("medicine_status", "medicines_taken", "medicines_pending")
# Worked out here from the model's list of answers, so the model is not asked for them.
_DERIVED_FIELDS = (*_MEDICINE_FIELDS, "medicine_answers")


def _extraction_fields() -> dict:
    """The report's fields, with words for the two scores, and one answer per medicine in place
    of the three medicine fields.

    Asked for those three directly, the model often called a medicine that was taken pending.
    The order matters: with `medicines` first or last, live replies lost the medicines, and
    with it first they lost the pain too.
    """
    fields = {}
    for name, field in HealthSummarySchema.model_fields.items():
        if name == _MEDICINE_FIELDS[0]:
            description = "Every medicine or supplement the parent was asked about and answered"
            fields["medicines"] = (list[MedicineAnswer], Field(description=description))
        elif name in _GRADED:
            grade, description = _GRADED[name]
            fields[grade] = (Grade, Field("not mentioned", description=description))
        elif name not in _DERIVED_FIELDS:
            fields[name] = (field.annotation, field)
    return fields


# What the model fills in.
ExtractedReport = create_model("HealthSummarySchema", **_extraction_fields())


def to_report(extracted: BaseModel) -> HealthSummarySchema:
    found = extracted.model_dump()
    for score, (grade, _) in _GRADED.items():
        found[score] = _GRADES[found.pop(grade)]
    # An answer about no named medicine cannot be shown or matched to a dose, so it is left out.
    answers = [m | {"name": name} for m in found.pop("medicines") if (name := m["name"].strip())]
    # Keep the position for dating two days of the same meal, never a positive claim.
    for answer in answers:
        if answer["answer"] == "took it":
            answer["answer"] = doses.NO_ANSWER
    status, _, pending = doses.tally(answers)
    # Made to write every field, the model leaves some blank: those keep their defaults.
    found = {k: v for k, v in found.items() if str(v).strip().lower() not in _BLANK}
    return HealthSummarySchema(
        **found,
        medicine_status=status,
        medicines_taken=[],
        medicines_pending=pending,
        medicine_answers=answers,
    )


SYSTEM_PROMPT = """You extract a health check-in report from a phone call transcript.
"Assistant" is the AI caller. "User" is the parent being checked on. The conversation is
usually in the call language named below, mixed with English words. Record only what the
parent actually said; never guess.

Rules:
- Write every field in English, whatever language was spoken: the family's trends and
  warnings read these words. Write names of people, foods and medicines in Latin letters.
- summary: two factual, warm sentences about the parent, written for their child. Refer to
  the parent by name, never address the child as "you", no filler. Never leave it empty. If
  the parent mentions any pain, illness or worry, it must say so.
- Medicines and supplements both count as medicines. Confirmations such as "haan li thi",
  "le li" or "done" mean "took it"; "bhool gaya" means "forgot it"; "baad mein lunga" or
  "raat ko lunga" mean "will take it later". Read the same meanings in whichever language the
  parent speaks. If the assistant names a medicine and the parent agrees, record that name.
- medicines: one entry for each dose the parent was asked about and answered. A medicine
  asked about for two times of day, such as last night and this morning, has two entries.
- Meal item lists hold food eaten TODAY only. Put evening tea and snacks in snacks_items. Put
  a meal the parent says they did not eat in skipped_meals. A meal they were asked about but
  did not answer is not skipped.
- Normalise spoken spellings of medicine names ("B-twelve" is B12).
- A medicine that is not in the known medical context also goes in concerns.
- mobility_issues, fluid_intake_mentioned, social_isolation_check: only if the parent brought
  them up (dizziness, falls, joint pain, water, being alone or having company).
- Use "Unknown" or an empty list for anything not discussed or unintelligible. A bare "no"
  without clear context is not a negative report. If the parent is clearly doing well, mood
  must say so.
- explicit_recording_refusal: true only for a clear objection to being recorded, such as
  "record mat karo" or "please don't record".
- concerns: list every pain, illness, fall, dizziness, low mood or worry the parent mentions
  (for example "knee pain since yesterday"), even when the summary mentions it. Pain also
  goes here, not only in mobility_issues."""


def has_medicine_metric(accepted: dict[str, dict]) -> bool:
    return any(_ALIASES.get(key.lower(), key.lower()) == "medicines" for key in accepted or {})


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
            # Bad news only: no call can confirm a dose (`doses.settle`).
            if status in ("pending", "missed", "skipped"):
                report.medicine_status = "pending" if status == "pending" else "missed"
        elif confirmed and details:
            field = {"mood": "mood", "sleep": "sleep", "activity": "hydration_activity"}.get(key)
            if field and getattr(report, field) == "Unknown":
                setattr(report, field, details)
    return report


def _safety(report: HealthReport) -> Disposition:
    # Ordinary aches still use the raw retry and protected-note fallback.
    return max((item.disposition for text in (report.summary, *report.concerns, *report.mobility_issues)
                for item in analyze(text).evidence if item.urgentCandidate), default=Disposition.NO_SIGNAL)


def _fill_gaps(report: HealthReport, retry: HealthReport) -> None:
    report.concerns = retry.concerns
    report.explicit_recording_refusal |= retry.explicit_recording_refusal
    if not report.medicine_answers:
        report.medicine_answers = retry.medicine_answers
        report.medicine_status = retry.medicine_status
        report.medicines_pending = retry.medicines_pending
    else:
        # Each sequence still carries day identity by position, including silent slots.
        report._retry_answers = tuple(retry.medicine_answers)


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
    report = to_report(await generate_json(SYSTEM_PROMPT, prompt, ExtractedReport))
    safety = _safety(report)
    if not report.concerns and mentions_pain(report.summary):
        # Now and then the model writes the pain in the summary and leaves empty the list the
        # family is warned from. Ask once more, and keep the first answer if that finds nothing.
        try:
            again = to_report(await generate_json(SYSTEM_PROMPT, prompt, ExtractedReport))
        except LLMUnavailable:
            pass
        else:
            safety = max(safety, _safety(again))
            _fill_gaps(report, again)
    represented = [*report.concerns, *report.mobility_issues]
    if safety == Disposition.URGENT and not any(disposition(t) == safety for t in represented):
        report.concerns.insert(0, call_notes.URGENT)
    elif safety == Disposition.FOLLOW_UP and not any(disposition(t) == safety for t in represented):
        report.concerns.insert(0, call_notes.FOLLOW_UP)
    apply_accepted_metrics(report, accepted_metrics)
    return report
