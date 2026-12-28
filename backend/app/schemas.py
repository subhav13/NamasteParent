"""Request, response and extraction models."""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal

import pytz
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, PrivateAttr, field_validator

from app import languages
from app.security import passwords

Gender = Literal["male", "female", "other", "prefer_not_to_say"]


def _check_timezone(value: str) -> str:
    if value not in pytz.all_timezones_set:
        raise ValueError("Invalid timezone")
    return value


def _check_call_time(value: str) -> str:
    if value < "07:00":
        raise ValueError("Calls can only be scheduled between 07:00 and 23:59")
    return value


def _check_text(value: str) -> str:
    value = value.strip()
    if any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError("Text contains control characters")
    return value


def _check_call_language(value: str) -> str:
    if value not in languages.CALL_LANGUAGES:
        raise ValueError("Calls are not available in this language")
    return value


def _check_reading_language(value: str) -> str:
    if value not in languages.READING_LANGUAGES:
        raise ValueError("Unsupported language")
    return value


def _check_not_blank(value: str) -> str:
    value = _check_text(value)
    if not value:
        raise ValueError("There is nothing to translate")
    return value


def _check_asked(value: str) -> str:
    value = " ".join(_check_text(value).split())
    if not value:
        raise ValueError("There is no question to ask")
    return value


CallLanguage = Annotated[str, AfterValidator(_check_call_language)]
ReadingLanguage = Annotated[str, AfterValidator(_check_reading_language)]
Phone = Annotated[str, Field(pattern=r"^\+[1-9]\d{7,14}$")]
Timezone = Annotated[str, AfterValidator(_check_timezone)]
CallTime = Annotated[
    str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$"), AfterValidator(_check_call_time)
]
Name = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_check_text)]
MedicalContext = Annotated[str, Field(max_length=2000), AfterValidator(_check_text)]
Age = Annotated[int, Field(ge=1, le=120)]


class ParentCreate(BaseModel):
    name: Name
    phone_number: Phone
    medical_context: MedicalContext = ""
    takes_medications: bool = False
    child_name: Name
    daily_call_time: CallTime = "09:00"
    call_frequency: Literal["daily"] = "daily"
    timezone: Timezone = "Asia/Kolkata"
    consent_confirmed: Literal[True]
    age: Age | None = None
    gender: Gender | None = None
    language: CallLanguage | None = None


class ParentUpdate(BaseModel):
    """Every field is optional. The parent's name cannot be changed."""

    phone_number: Phone | None = None
    medical_context: MedicalContext | None = None
    takes_medications: bool | None = None
    child_name: Name | None = None
    daily_call_time: CallTime | None = None
    call_frequency: Literal["daily"] | None = None
    timezone: Timezone | None = None
    consent_confirmed: bool | None = None
    age: Age | None = None
    gender: Gender | None = None
    language: CallLanguage | None = None
    weekly_call_goal: Annotated[int, Field(ge=1, le=7)] | None = None


class FamilyDay(BaseModel):
    """A day the family talked with a parent, and when they last said so.

    The moment is what tells a talk before a check-in from one after it.
    """

    day: date
    created_at: datetime


class FamilyCalls(BaseModel):
    """The days the family says they talked with a parent, oldest first, and their aim."""

    goal: int
    days: list[FamilyDay]


class PauseRequest(BaseModel):
    paused_until: AwareDatetime


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid email address.")
    return email


Email = Annotated[str, AfterValidator(normalize_email)]


class Credentials(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=passwords.MAX_LENGTH)


class Registration(Credentials):
    password: str = Field(min_length=passwords.MIN_LENGTH, max_length=passwords.MAX_LENGTH)
    name: Name | None = None


class AuthUser(BaseModel):
    id: str
    email: str
    name: str | None = None


class Session(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUser


class UserProfile(BaseModel):
    id: str
    name: str | None = None
    email: str | None = None
    phone_number: str | None = None
    age: int | None = None
    gender: str | None = None
    reading_language: str = languages.DEFAULT_READING_LANGUAGE

    @field_validator("reading_language", mode="before")
    @classmethod
    def _resolve(cls, value: Any) -> str:
        return languages.reading_language(value)


class UserProfileUpdate(BaseModel):
    name: Name | None = None
    phone_number: Phone | None = None
    age: Age | None = None
    gender: Gender | None = None
    reading_language: ReadingLanguage | None = None


class TriggerCallRequest(BaseModel):
    # Manual calls always count against the monthly allowance.
    is_ad_hoc: Literal[True] = True


class RetryCallRequest(BaseModel):
    parent_id: str
    attempt_number: int = Field(ge=2, le=5)
    failed_call_id: str | None = None


class BusyCallbackRequest(BaseModel):
    parent_id: str
    delay_minutes: int
    reason: str
    is_ad_hoc: bool = False
    originating_call_id: str | None = None


class TimeoutMonitorRequest(BaseModel):
    call_log_id: str


class MedicineAnswer(BaseModel):
    name: str = Field(description="The medicine, in Latin letters")
    dose: Literal["breakfast", "lunch", "dinner", "bedtime", "not said"] = Field(
        "not said", description="The meal or bedtime this answer is about"
    )
    answer: Literal["took it", "forgot it", "will take it later", "refused it"] = Field(
        description="What the parent said about it"
    )


class DoseAnswer(MedicineAnswer):
    """An answer as it is kept. Code gives it its day: the model is never asked for one.

    "no answer" is a dose a call had to ask about and did not hear of. "due later" is what was
    said of a dose whose time had not come: it says nothing of the day yet.
    """

    answer: Literal[
        "took it", "forgot it", "will take it later", "refused it", "not verified", "no answer", "due later"
    ]
    day: str | None = None  # the day the dose was due, such as 2027-01-04


class HealthReport(BaseModel):
    """What one check-in call found. Unmentioned topics keep their defaults."""

    summary: str = Field("", description="Two factual sentences about the parent, for the family")
    mood: str = Field("Unknown", description="One word, or Unknown")
    mood_score: int = Field(0, description="1 (very poor) to 5 (excellent), 0 if unknown")
    sleep: str = Field("Unknown", description="Short description, or Unknown")
    sleep_score: int = Field(0, description="1 (very poor) to 5 (excellent), 0 if unknown")
    hydration_activity: str = Field("Unknown", description="Water or exercise, or Unknown")
    medicine_status: str = Field("unknown", description="taken, missed, pending, partial or unknown")
    medicines_taken: list[str] = Field(default_factory=list)
    medicines_pending: list[str] = Field(default_factory=list)
    medicine_answers: list[DoseAnswer] = Field(default_factory=list)  # one per dose asked about
    # A second reading of the same call, never a persisted or model-supplied field.
    _retry_answers: tuple[DoseAnswer, ...] = PrivateAttr(default=())
    breakfast_items: list[str] = Field(default_factory=list)
    lunch_items: list[str] = Field(default_factory=list)
    dinner_items: list[str] = Field(default_factory=list)
    snacks_items: list[str] = Field(default_factory=list)
    skipped_meals: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    mobility_issues: list[str] = Field(default_factory=list)
    fluid_intake_mentioned: str | None = None
    social_isolation_check: str | None = None
    vitality_score: int | None = Field(None, description="Leave null")

    @field_validator("medicine_status", mode="before")
    @classmethod
    def _lower_status(cls, value: Any) -> str:
        return str(value or "unknown").lower()


class NoteTranslation(BaseModel):
    """A check-in's summary and worries in the reader's language."""

    language: str
    summary: str
    concerns: list[str] = Field(default_factory=list)


class NoteTranslationRequest(BaseModel):
    language: ReadingLanguage


class NoteEvidence(BaseModel):
    """Where in the parent's own words a worry of the note was said."""

    concern: str
    line: int | None  # of the transcript, counted from 0, always the parent's; None: not found


class FamilyLine(BaseModel):
    """The line of the parent's own that says something for their family."""

    line: int


class CallLogResponse(BaseModel):
    id: str
    created_at: datetime
    status: str
    attempt_count: int = 1
    is_ad_hoc: bool = False
    transcript: str | None = None
    summary: str | None = None
    failure_reason: str | None = None
    recording_url: str | None = None
    mood: str | None = None
    # The note's own grade, 1 (very poor) to 5. 0 or missing: not graded.
    mood_score: int | None = None
    sleep_score: int | None = None
    medicine_status: str | None = None
    medicines_taken: list[str] = Field(default_factory=list)
    medicines_pending: list[str] = Field(default_factory=list)
    medicine_answers: list[DoseAnswer] = Field(default_factory=list)
    breakfast_items: list[str] = Field(default_factory=list)
    lunch_items: list[str] = Field(default_factory=list)
    dinner_items: list[str] = Field(default_factory=list)
    snacks_items: list[str] = Field(default_factory=list)
    skipped_meals: list[str] = Field(default_factory=list)
    sleep: str | None = None
    hydration_activity: str | None = None
    concerns: list[str] = Field(default_factory=list)
    evidence: list[NoteEvidence] = Field(default_factory=list)  # no entry: not checked
    evidence_pending: bool = False  # the check is still running
    family_line: FamilyLine | None = None
    vitality_score: int | None = None
    mobility_issues: list[str] = Field(default_factory=list)
    fluid_intake_mentioned: str | None = None
    social_isolation_check: str | None = None
    dynamic_reschedule: dict[str, Any] | None = None
    invalid_conversation_retry_scheduled: bool | None = None
    translation: NoteTranslation | None = None


DocumentKind = Literal["prescription", "lab_report"]
Slot = Literal[
    "before_breakfast",
    "after_breakfast",
    "before_lunch",
    "after_lunch",
    "before_dinner",
    "after_dinner",
    "bedtime",
]


def _check_named(value: str) -> str:
    value = _check_text(value)
    if not value:
        raise ValueError("Every medicine needs a name")
    return value


class ConfirmedMedicine(BaseModel):
    name: Annotated[str, Field(max_length=100), AfterValidator(_check_named)]
    strength: Annotated[str, Field(max_length=60), AfterValidator(_check_text)] = ""
    slots: Annotated[list[Slot], Field(max_length=7)]  # none: never asked about
    days: Annotated[int, Field(ge=1, le=365)] | None = None  # None: until removed


class ConfirmedFollowUp(BaseModel):
    date: date
    note: Annotated[str, Field(max_length=120), AfterValidator(_check_text)] = ""


class RowAnswer(BaseModel):
    """What the family did about one line the two readers did not agree on."""

    row: Annotated[int, Field(ge=0, lt=40)]  # its place in what was read
    # "first" or "second": that reading; "typed": neither; "checked": read by one, and it is on
    # the paper; "removed": taken out.
    choice: Literal["first", "second", "typed", "checked", "removed"]


class PrescriptionConfirm(BaseModel):
    """What the family says is right. Nothing else ever reaches a call."""

    medicines: Annotated[list[ConfirmedMedicine], Field(max_length=12)] = []
    follow_up: ConfirmedFollowUp | None = None
    answers: Annotated[list[RowAnswer], Field(max_length=40)] = []


class NewQuestion(BaseModel):
    """The one text a family member confirmed: what the call gets."""

    text: Annotated[str, Field(max_length=200), AfterValidator(_check_asked)]
    language: ReadingLanguage
    # What speech recognition heard, when it was said rather than typed: the gate reads it too.
    heard: Annotated[str, Field(max_length=5000)] | None = None


class FamilyQuestion(BaseModel):
    id: str
    text: str
    language: str
    status: Literal["waiting", "had", "answered", "returned"]
    unanswered: int  # calls on which Asha put it and no answer was found
    unchecked: int = 0  # calls that had it where nobody looked
    unreached: int = 0  # calls that had it where Asha never got to it
    call_id: str | None = None
    answer: str | None = None  # a line of the transcript, never a summary
    answer_to: str | None = None
    created_at: datetime
    next: bool = False  # on the list for the next call
    refused: str | None = None  # why a waiting one will not be asked after all


class QuestionChange(BaseModel):
    heard: str
    wrote: str


class HeardNote(BaseModel):
    """What Dictate made of a voice note, for the family to check. Nothing of it is saved."""

    transcript: str
    text: str
    changed: list[QuestionChange]
    questions: list[str]
    refused: str | None = None


class TranslateRequest(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=1000), AfterValidator(_check_not_blank)]
    source_language: ReadingLanguage
    target_language: ReadingLanguage


class Translation(BaseModel):
    translated_text: str


class SpeechRequest(BaseModel):
    # One sentence or two, in a language calls are made in.
    text: Annotated[str, Field(min_length=1, max_length=300), AfterValidator(_check_not_blank)]
    language: CallLanguage


class TransliterateRequest(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=1000), AfterValidator(_check_not_blank)]
    language: CallLanguage


class LatinLetters(BaseModel):
    text: str
