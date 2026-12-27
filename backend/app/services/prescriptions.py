"""Prescriptions and lab reports: read by Sarvam, corrected and confirmed by the family.

What was read is a draft. Only what a family member confirms becomes a reminder, and only
reminders can reach a call.
"""

import asyncio
import io
import uuid
from datetime import date, timedelta
from typing import Any

from fastapi import BackgroundTasks, HTTPException
from pypdf import PdfReader

from app import database
from app.db.query import Statement
from app.logger import logger
from app.schemas import PrescriptionConfirm, RowAnswer
from app.services import comparison, document_ai, dose_times, second_reader
from app.utils.scheduling import parse_iso, to_local, utc_now
from config import settings

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 5
MAX_ROWS = 40  # of what is read; far more than one document holds
MAX_TEXT = 120
# Below this, the family is asked to look twice. Wrong and right readings both occur under it.
UNSURE_BELOW = 0.6
# Sarvam takes seconds. After this, something is wrong and the family should try again.
GIVE_UP_AFTER = timedelta(minutes=15)
# What the form allows the second reader beyond its own time limit, to save what it saw. After
# both, the form opens with one reading: the server may have restarted in between.
SAVE_SECONDS = 5

WRONG_TYPE = "Please choose a PDF, a JPEG or a PNG."
TOO_LARGE = "This file is too large. The limit is 10 MB."
TOO_LONG = f"This document has too many pages. The limit is {MAX_PAGES}."
LOCKED = "This PDF is locked or damaged. Try a photo of the paper instead."
LIMIT_REACHED = "You have used today's allowance for documents. It starts again at midnight UTC."
NOT_FOUND = HTTPException(status_code=404, detail="Prescription not found.")

_ROWS = {"prescription": "medicines", "lab_report": "tests"}
_COLUMNS = {
    "prescription": ("name", "strength", "frequency", "food", "duration"),
    "lab_report": ("name", "value", "unit", "range", "flag"),
}


def media_type(document: bytes) -> str | None:
    """Judged by its first bytes: a browser's word for it is not enough."""
    if document.startswith(b"%PDF-"):
        return "application/pdf"
    if document.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if document.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def _count_pages(document: bytes) -> int:
    reader = PdfReader(io.BytesIO(document))
    if reader.is_encrypted:
        raise ValueError("locked")
    return len(reader.pages)


async def _pages(document: bytes, kind: str) -> int:
    if kind != "application/pdf":
        return 1
    try:
        pages = await asyncio.to_thread(_count_pages, document)
    except Exception as e:  # a damaged file can raise nearly anything
        raise HTTPException(status_code=422, detail=LOCKED) from e
    if pages < 1:
        raise HTTPException(status_code=422, detail=LOCKED)
    if pages > MAX_PAGES:
        raise HTTPException(status_code=422, detail=TOO_LONG)
    return pages


async def submit(
    user_id: str,
    parent_id: str,
    kind: str,
    language: str,
    document: bytes,
    later: BackgroundTasks,
) -> dict:
    """Send a document to be read. Everything that can be refused is refused before it is sent.

    The document is saved, and the upload answered, as soon as Document AI has taken it: that read
    is paid for, and nothing after it may lose it. A second reading is added `later`.
    """
    if len(document) > MAX_BYTES:
        raise HTTPException(status_code=413, detail=TOO_LARGE)
    form = media_type(document)
    if not form:
        raise HTTPException(status_code=415, detail=WRONG_TYPE)
    if not document_ai.is_set_up():
        raise HTTPException(status_code=503, detail=document_ai.NOT_SET_UP)
    pages = await _pages(document, form)
    try:
        allowed = await database.take_document_allowance(
            user_id, pages, settings.MAX_DAILY_DOCUMENT_PAGES_PER_USER
        )
    except database.DatabaseError as e:
        logger.error(f"[Documents] Allowance check failed with database code {e.code}.")
        raise HTTPException(status_code=503, detail=document_ai.BUSY) from e
    if not allowed:
        raise HTTPException(status_code=429, detail=LIMIT_REACHED)

    row_id = str(uuid.uuid4())
    try:
        job_id = await document_ai.submit(document, form, kind, language, row_id)
    except document_ai.DocumentFailed as e:
        await _give_back(user_id, pages)
        raise HTTPException(status_code=503, detail=str(e)) from e
    second = kind == "prescription" and settings.SECOND_READER
    waiting = second_reader.Reading(settings.SARVAM_SECOND_READER_MODEL, why_not=second_reader.WAITING)
    saved = await database.with_retries(
        lambda: database.execute(
            database.table("prescriptions").upsert(
                {
                    "id": row_id,
                    "parent_id": parent_id,
                    "kind": kind,
                    "status": "reading",
                    "job_id": job_id,
                    "second_reading": waiting.kept() if second else None,
                },
                "id",
            )
        )
    )
    # Only of a page that Document AI took: that one has counted against the day, so the second
    # readings are limited with it. The page is not kept, so it is read now or never.
    if second:
        later.add_task(_read_again, row_id, document, form)
    return present(saved.data[0], [])


async def _read_again(row_id: str, document: bytes, form: str) -> None:
    """The second reading, saved beside the first while the document is still being read."""
    looked = (await second_reader.read(document, form)).kept()
    try:
        await database.execute(
            database.table("prescriptions")
            .update({"second_reading": looked})
            .eq("id", row_id)
            .eq("status", "reading")
        )
    except database.DatabaseError as e:  # the form opens with one reading once its wait is over
        logger.warning(f"[Documents] A second reading was not saved (database code {e.code}).")


def _waiting_for_second(row: dict) -> bool:
    if (row.get("second_reading") or {}).get("why_not") != second_reader.WAITING:
        return False
    allowed = timedelta(seconds=second_reader.TIMEOUT_SECONDS + SAVE_SECONDS)
    return utc_now() - parse_iso(row["created_at"]) <= allowed


async def _give_back(user_id: str, pages: int) -> None:
    try:
        await database.return_document_allowance(user_id, pages)
    except database.DatabaseError as e:
        logger.warning(f"[Documents] Pages were not given back (database code {e.code}).")


# --- what was read ---


def _text(value: object) -> str:
    return " ".join(str(value).split())[:MAX_TEXT] if isinstance(value, (str, int, float)) else ""


def _confidence(node: object, name: str) -> float:
    field = node.get(name) if isinstance(node, dict) else None
    value = field.get("confidence") if isinstance(field, dict) else None
    return value if isinstance(value, (int, float)) else 0.0


def tidy_row(kind: str, read: object) -> dict[str, Any] | None:
    """One line of a reading, with when it is taken worked out. None if it names nothing."""
    if not isinstance(read, dict):
        return None
    item: dict[str, Any] = {name: _text(read.get(name)) for name in _COLUMNS[kind]}
    if not item["name"]:
        return None
    if kind == "prescription":
        timing = dose_times.timing(item["frequency"], item["food"])
        item |= {
            "slots": timing.slots,
            "timing_note": timing.note,
            "days": dose_times.days(item["duration"]),
        }
    return item


def with_second(draft: dict[str, Any], looked: dict[str, Any] | None) -> dict[str, Any]:
    """The draft with what the second reader made of each line, or why it did not read the page.

    It never raises. The first reading is saved with it, and an error here would leave the document
    "being read" for ever.
    """
    if not looked:
        return draft
    why_not = looked["why_not"]
    if why_not == second_reader.WAITING:  # its time is over
        why_not = second_reader.LATE
    second = {"by": looked["by"], "why_not": why_not, "also": []}
    if looked["medicines"] is None:
        return draft | {"second": second}
    try:
        rows = [row for read in looked["medicines"] if (row := tidy_row("prescription", read))]
        medicines, also = comparison.compare(draft["medicines"], rows)
    except Exception as e:  # our own rules failing must not cost the family the first reading
        logger.error(f"[Documents] Two readings could not be compared ({type(e).__name__}).")
        return draft | {"second": second | {"why_not": second_reader.FAILED}}
    return draft | {"medicines": medicines, "second": second | {"also": also}}


def make_draft(kind: str, reading: document_ai.Reading) -> dict[str, Any]:
    """Tidy fields for the family to check. Whatever is not text of a sensible length is dropped."""
    result, notes = reading.result or {}, reading.annotations or {}
    rows, columns = _ROWS[kind], _COLUMNS[kind]
    found = result.get(rows) if isinstance(result.get(rows), list) else []
    marks = notes.get(rows) if isinstance(notes.get(rows), list) else []
    items = []
    for index, row in enumerate(found[:MAX_ROWS]):
        if not (item := tidy_row(kind, row)):
            continue
        mark = marks[index] if index < len(marks) else None
        item["unsure"] = [
            name for name in columns if item[name] and _confidence(mark, name) < UNSURE_BELOW
        ]
        items.append(item)
    printed = _text(result.get("follow_up_date"))
    day = dose_times.printed_date(printed)
    follow_up = {
        "printed": printed,
        "date": day.isoformat() if day else None,
        "note": _text(result.get("follow_up_note")),
        "unsure": bool(printed) and _confidence(notes, "follow_up_date") < UNSURE_BELOW,
    }
    return {rows: items, "follow_up": follow_up, "partial": reading.partial}


async def _owned(parent_id: str, prescription_id: str) -> dict:
    """The caller has already checked that the parent is theirs."""
    found = await database.execute(
        database.table("prescriptions")
        .select("*")
        .eq("id", prescription_id)
        .eq("parent_id", parent_id)
    )
    if not found.data:
        raise NOT_FOUND
    return found.data[0]


async def _finish(row: dict, updates: dict) -> dict:
    """Only a document still being read can change: two browser tabs may ask at once."""
    changed = await database.execute(
        database.table("prescriptions")
        .update(updates)
        .eq("id", row["id"])
        .eq("status", "reading")
    )
    return changed.data[0] if changed.data else await _owned(row["parent_id"], row["id"])


async def progress(parent_id: str, prescription_id: str) -> dict:
    """The document. While it is being read, this asks Sarvam once and saves what it says."""
    row = await _owned(parent_id, prescription_id)
    if row["status"] == "reading" and not _waiting_for_second(row):
        try:
            reading = await document_ai.check(row["job_id"])
        except document_ai.DocumentFailed:
            reading = document_ai.Reading("reading")  # the dashboard asks again in a moment
        if reading.status == "done":
            draft = make_draft(row["kind"], reading)
            empty = not draft[_ROWS[row["kind"]]] and not draft["follow_up"]["printed"]
            draft = with_second(draft, row.get("second_reading"))
            updates = {"status": "failed"} if empty else {"status": "review", "draft": draft}
            row = await _finish(row, updates)
        elif reading.status == "failed" or _too_old(row):
            row = await _finish(row, {"status": "failed"})
    return present(row, await _reminders(parent_id))


def _too_old(row: dict) -> bool:
    return utc_now() - parse_iso(row["created_at"]) > GIVE_UP_AFTER


async def _reminders(parent_id: str) -> list[dict]:
    rows = await database.execute(
        database.table("care_reminders").select("*").eq("parent_id", parent_id).order("id")
    )
    return rows.data


async def documents(parent_id: str) -> list[dict]:
    rows = await database.execute(
        database.table("prescriptions")
        .select("*")
        .eq("parent_id", parent_id)
        .order("created_at", desc=True)
        .limit(20)
    )
    reminders = await _reminders(parent_id) if rows.data else []
    return [present(row, reminders) for row in rows.data]


def present(row: dict, reminders: list[dict]) -> dict:
    own = [r for r in reminders if r["prescription_id"] == row["id"]]
    return {
        **{k: row[k] for k in ("id", "kind", "status", "created_at")},
        "draft": row.get("draft"),
        "reminders": [
            {k: r[k] for k in ("kind", "title", "strength", "slots", "starts_on", "ends_on")}
            for r in own
        ],
    }


# --- what the family confirms ---


async def confirm(parent: dict, prescription_id: str, payload: PrescriptionConfirm) -> dict:
    row = await _owned(parent["id"], prescription_id)
    if row["status"] not in ("review", "confirmed"):
        raise HTTPException(status_code=409, detail="This document has not been read yet.")
    # Once, before the first confirmation: each difference has to be answered.
    if row["status"] == "review" and (open_line := _unanswered(row.get("draft"), payload.answers)):
        raise HTTPException(status_code=422, detail=open_line)
    if row["kind"] == "lab_report" and payload.medicines:
        raise HTTPException(status_code=422, detail="A lab report has no medicines to ask about.")
    # A lab report can be kept for its values alone. A prescription with nothing in it cannot.
    if row["kind"] != "lab_report" and not payload.medicines and not payload.follow_up:
        raise HTTPException(status_code=422, detail="There is nothing to confirm.")
    today = to_local(utc_now(), parent.get("timezone")).date()
    follow_up = payload.follow_up
    if follow_up and follow_up.date < today:
        raise HTTPException(status_code=422, detail="The follow-up date has already passed.")

    common = {"parent_id": parent["id"], "prescription_id": row["id"], "starts_on": str(today)}
    rows = [
        {
            **common,
            "id": f"{row['id']}-{index:02d}",
            "kind": "medicine",
            "title": medicine.name,
            "strength": medicine.strength,
            "slots": medicine.slots,
            "ends_on": _last_day(today, medicine.days),
        }
        for index, medicine in enumerate(payload.medicines)
    ]
    if follow_up:
        rows.append(
            {
                **common,
                "id": f"{row['id']}-follow-up",
                "kind": "follow_up",
                "title": follow_up.note,
                "ends_on": follow_up.date.isoformat(),
            }
        )
    # All of it or none: half a prescription would be asked about as if it were the whole.
    statements: list[Statement] = [
        database.table("prescriptions")
        .update({"status": "confirmed"})
        .eq("id", row["id"])
        .in_("status", ["review", "confirmed"])
        .statement(),
        database.table("care_reminders").delete().eq("prescription_id", row["id"]).statement(),
        *(database.table("care_reminders").insert(values).statement() for values in rows),
    ]
    await database.execute_all(statements)
    return present({**row, "status": "confirmed"}, await _reminders(parent["id"]))


def _unanswered(draft: dict | None, answers: list[RowAnswer]) -> str | None:
    """Why this cannot be confirmed yet: a line the two readers did not agree on, unanswered."""
    given = {answer.row: answer.choice for answer in answers}
    for line, row in enumerate((draft or {}).get("medicines", [])):
        check, choice = row.get("check"), given.get(line)
        if check == "differ" and choice not in ("first", "second", "typed", "removed"):
            return f"The two readers differ on {row['name']}. Choose a reading, or type it."
        if check == "only_first" and choice not in ("checked", "removed"):
            return f"Only one reader saw {row['name']}. Check it on the paper, or remove it."
    return None


def _last_day(today: date, days: int | None) -> str | None:
    return (today + timedelta(days=days - 1)).isoformat() if days else None


async def remove(parent_id: str, prescription_id: str) -> None:
    """Its reminders go with it."""
    await _owned(parent_id, prescription_id)
    await database.execute(
        database.table("prescriptions").delete().eq("id", prescription_id)
    )
