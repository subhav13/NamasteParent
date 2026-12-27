"""From a photo to a confirmed reminder, through the API and a real database."""

import asyncio
import io
import json
from datetime import timedelta

import pytest
from conftest import OTHER_USER_ID
from pypdf import PdfWriter

from app import database
from app.services import document_ai, prescriptions, second_reader
from app.services.call_plan import plan_call, takes_medicines
from app.services.document_ai import DocumentFailed, Reading
from app.utils.scheduling import to_local, utc_now
from config import settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
RESULT = {
    "medicines": [
        {"name": "Metformin", "strength": "500 mg", "frequency": "1-0-1", "food": "PC", "duration": "30 days"},
        {"name": "Paracetamol", "strength": "650 mg", "frequency": "SOS", "food": None, "duration": None},
        {"name": None, "strength": "5 mg"},
        "not a row",
    ],
    "follow_up_date": "04/01/2027",
    "follow_up_note": "fasting sugar report",
}  # fmt: skip
SURE, UNSURE = {"confidence": 0.95}, {"confidence": 0.28}
ANNOTATIONS = {
    "medicines": [
        {"name": SURE, "strength": SURE, "frequency": UNSURE, "food": SURE, "duration": SURE},
        {"name": SURE, "strength": SURE, "frequency": SURE},
    ],
    "follow_up_date": SURE,
}
MEDICINE = {"name": "Metformin", "strength": "500 mg", "slots": ["after_dinner"], "days": 30}


def pdf(pages: int, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.fixture
def sarvam(monkeypatch):
    """Stands in for the Document AI client."""
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    state = type("State", (), {})()
    state.sent, state.error = [], None
    state.reading = Reading("done", result=RESULT, annotations=ANNOTATIONS)

    async def submit(document, media_type, kind, language, key):
        state.sent.append((document, media_type, kind, language, key))
        if state.error:
            raise state.error
        return "job-1"

    async def check(job_id):
        assert job_id == "job-1"
        if isinstance(state.reading, Exception):
            raise state.reading
        return state.reading

    monkeypatch.setattr(document_ai, "submit", submit)
    monkeypatch.setattr(document_ai, "check", check)

    # The second reader agrees unless a test says otherwise: see test_two_readers.py.
    state.second = [{"name": row["name"], "strength": row["strength"], "frequency": row["frequency"],
                     "food": row["food"] or "", "duration": row["duration"] or ""}
                    for row in RESULT["medicines"] if isinstance(row, dict) and row["name"]]
    state.looked = []

    async def look(document, media_type):
        state.looked.append((document, media_type))
        if media_type == "application/pdf":
            return second_reader.Reading("gemma4", why_not=second_reader.PDF)
        if state.second is None:
            return second_reader.Reading("gemma4", why_not=second_reader.FAILED)
        return second_reader.Reading("gemma4", medicines=state.second)

    monkeypatch.setattr(second_reader, "read", look)
    return state


@pytest.fixture
def parent(add_parent):
    return add_parent()


def url(parent, rest="") -> str:
    return f"/api/parents/{parent['id']}/prescriptions{rest}"


def send(client, parent, document=PNG, kind="prescription", **query):
    query = "&".join(f"{k}={v}" for k, v in {"kind": kind, **query}.items())
    return client.post(url(parent, f"?{query}"), content=document)


def read(client, parent, **options) -> dict:
    sent = send(client, parent, **options)
    assert sent.status_code == 202, sent.text
    return client.get(url(parent, f"/{sent.json()['id']}")).json()


def confirm(client, parent, document, **body):
    return client.put(url(parent, f"/{document['id']}/confirm"), json=body)


def pages_used() -> int:
    rows = asyncio.run(database.execute(database.table("document_usage").select("*"))).data
    return sum(int(row["pages"]) for row in rows)


def reminders(parent) -> list[dict]:
    return asyncio.run(database.get_confirmed_reminders(parent["id"]))


def test_a_document_is_sent_read_and_shown_for_review(client, sarvam, parent):
    sent = send(client, parent, language="hi-IN")
    assert sent.status_code == 202
    body = sent.json()
    assert (body["kind"], body["status"], body["draft"]) == ("prescription", "reading", None)
    assert sarvam.sent == [(PNG, "image/png", "prescription", "hi-IN", body["id"])]

    shown = client.get(url(parent, f"/{body['id']}")).json()
    assert shown["status"] == "review" and shown["reminders"] == []
    first, second = shown["draft"]["medicines"]  # rows without a name are dropped
    assert first == {
        "name": "Metformin", "strength": "500 mg", "frequency": "1-0-1", "food": "PC",
        "duration": "30 days", "unsure": ["frequency"],
        "slots": ["after_breakfast", "after_dinner"], "timing_note": "", "days": 30, "check": "same",
    }  # fmt: skip
    assert (second["slots"], second["timing_note"], second["days"]) == ([], "as_needed", None)
    assert shown["draft"]["second"] == {"by": "gemma4", "why_not": None, "also": []}
    assert sarvam.looked == [(PNG, "image/png")]  # the photo, and nothing of the first reading
    assert shown["draft"]["follow_up"] == {
        "printed": "04/01/2027", "date": "2027-01-04", "note": "fasting sugar report", "unsure": False
    }  # fmt: skip
    assert client.get(url(parent)).json() == [shown]
    assert "job_id" not in shown and "job-1" not in json.dumps(shown)


def test_a_lab_report_keeps_its_values_and_makes_no_medicine(client, sarvam, parent):
    row = {"name": "HbA1c", "value": "7.4", "unit": "%", "range": "4.0 - 5.6", "flag": "H"}
    sarvam.reading = Reading("done", result={"tests": [row]}, annotations={})
    shown = read(client, parent, kind="lab_report")
    assert shown["draft"]["tests"] == [{**row, "unsure": ["name", "value", "unit", "range", "flag"]}]
    assert confirm(client, parent, shown, medicines=[MEDICINE]).status_code == 422
    assert reminders(parent) == []


def test_nothing_is_a_reminder_until_it_is_confirmed(client, sarvam, parent):
    shown = read(client, parent)
    assert reminders(parent) == []
    tomorrow = to_local(utc_now(), None).date() + timedelta(days=1)
    follow_up = {"date": str(tomorrow), "note": "sugar test"}
    answer = confirm(client, parent, shown, medicines=[MEDICINE], follow_up=follow_up)
    assert answer.status_code == 200, answer.text
    today = str(tomorrow - timedelta(days=1))
    medicine, visit = answer.json()["reminders"]
    assert medicine == {
        "kind": "medicine", "title": "Metformin", "strength": "500 mg", "slots": ["after_dinner"],
        "starts_on": today, "ends_on": str(tomorrow + timedelta(days=28)),
    }  # fmt: skip
    assert (visit["kind"], visit["title"], visit["ends_on"]) == ("follow_up", "sugar test", str(tomorrow))
    assert [r["title"] for r in reminders(parent)] == ["Metformin", "sugar test"]
    # The strength is for the family: it is not even read for a call.
    assert "strength" not in reminders(parent)[0]


def family(client) -> dict:
    return client.get("/api/parents").json()[0]


def test_a_confirmed_medicine_counts_everywhere_until_it_ends_or_goes(client, sarvam, parent):
    """Though the family never ticked "takes medicines"."""
    assert family(client)["medicines_confirmed"] is False
    shown = read(client, parent)
    assert family(client)["medicines_confirmed"] is False  # read, not yet agreed to

    confirm(client, parent, shown, medicines=[MEDICINE])
    listed = family(client)
    assert (listed["medicines_confirmed"], listed["takes_medications"]) == (True, False)
    context = asyncio.run(database.get_parent_context(parent["id"]))
    assert takes_medicines(context) and "medicines" in plan_call(context, noon()).topics
    renamed = client.put(f"/api/parents/{parent['id']}", json={"child_name": "Ravi"})
    assert renamed.json()["medicines_confirmed"] is True

    day = str(to_local(utc_now(), None).date() - timedelta(days=40))
    run_out = database.table("care_reminders").update({"ends_on": day})
    asyncio.run(database.execute(run_out.eq("parent_id", parent["id"])))
    assert family(client)["medicines_confirmed"] is False

    confirm(client, parent, shown, medicines=[MEDICINE])
    assert client.delete(url(parent, f"/{shown['id']}")).status_code == 204
    assert family(client)["medicines_confirmed"] is False


def noon():
    return to_local(utc_now(), None).replace(hour=12, minute=0)


def test_a_lab_report_can_be_kept_with_nothing_to_remind_about(client, sarvam, parent):
    row = {"name": "HbA1c", "value": "7.4", "unit": "%", "range": "4.0 - 5.6", "flag": "H"}
    sarvam.reading = Reading("done", result={"tests": [row]}, annotations={})
    shown = read(client, parent, kind="lab_report")
    kept = confirm(client, parent, shown, medicines=[])
    assert kept.status_code == 200, kept.text
    assert (kept.json()["status"], kept.json()["reminders"]) == ("confirmed", [])
    assert reminders(parent) == [] and family(client)["medicines_confirmed"] is False


def test_confirming_again_replaces_and_deleting_removes(client, sarvam, parent):
    shown = read(client, parent)
    confirm(client, parent, shown, medicines=[MEDICINE, {"name": "Amlodipine", "slots": []}])
    confirm(client, parent, shown, medicines=[{"name": "Telmisartan", "slots": ["bedtime"]}])
    assert [(r["title"], r["slots"], r["ends_on"]) for r in reminders(parent)] == [
        ("Telmisartan", ["bedtime"], None)
    ]
    assert client.delete(url(parent, f"/{shown['id']}")).status_code == 204
    assert reminders(parent) == [] and client.get(url(parent)).json() == []


def test_a_confirmation_that_fails_halfway_changes_nothing(client, sarvam, parent, monkeypatch):
    shown = read(client, parent)
    confirm(client, parent, shown, medicines=[MEDICINE])
    # The second row breaks a rule of the table, after the old reminders were deleted.
    monkeypatch.setattr(prescriptions, "_last_day", lambda today, days: "nonsense" if days else None)
    bad = [{"name": "Amlodipine", "slots": []}, {"name": "Broken", "slots": [], "days": 3}]
    with pytest.raises(database.DatabaseError):
        confirm(client, parent, shown, medicines=bad)
    assert [r["title"] for r in reminders(parent)] == ["Metformin"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"medicines": []},
        {"medicines": [{**MEDICINE, "name": "  "}]},
        {"medicines": [{**MEDICINE, "slots": ["at tea time"]}]},
        {"medicines": [{**MEDICINE, "days": 0}]},
        {"medicines": [MEDICINE] * 13},
        {"follow_up": {"date": "2020-01-01", "note": "long ago"}},
        {"follow_up": {"date": "soon"}},
    ],
)
def test_what_cannot_be_confirmed(client, sarvam, parent, body):
    shown = read(client, parent)
    assert confirm(client, parent, shown, **body).status_code == 422
    assert reminders(parent) == []


def test_a_document_that_is_not_read_yet_cannot_be_confirmed(client, sarvam, parent):
    sent = send(client, parent).json()
    assert confirm(client, parent, sent, medicines=[MEDICINE]).status_code == 409


@pytest.mark.parametrize(
    "document, status, detail",
    [
        (b"", 415, prescriptions.WRONG_TYPE),
        (b"GIF89a", 415, prescriptions.WRONG_TYPE),
        (b"<html>%PDF-", 415, prescriptions.WRONG_TYPE),
        (b"%PDF-1.7 but damaged", 422, prescriptions.LOCKED),
        (pdf(1, "secret"), 422, prescriptions.LOCKED),
        (pdf(6), 422, prescriptions.TOO_LONG),
        (PNG + b"\0" * prescriptions.MAX_BYTES, 413, prescriptions.TOO_LARGE),
    ],
    ids=["empty", "gif", "disguised", "damaged", "locked", "long", "large"],
)
def test_what_is_refused_before_anything_is_sent(client, sarvam, parent, document, status, detail):
    answer = send(client, parent, document)
    assert (answer.status_code, answer.json()["detail"]) == (status, detail)
    assert not sarvam.sent and pages_used() == 0


def test_the_daily_limit_counts_pages(client, sarvam, parent, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DAILY_DOCUMENT_PAGES_PER_USER", 6)
    assert send(client, parent, pdf(5)).status_code == 202
    refused = send(client, parent, pdf(2))
    assert (refused.status_code, refused.json()["detail"]) == (429, prescriptions.LIMIT_REACHED)
    assert send(client, parent).status_code == 202
    assert len(sarvam.sent) == 2 and pages_used() == 6


def test_pages_that_were_not_accepted_are_given_back(client, sarvam, parent):
    sarvam.error = DocumentFailed(document_ai.BUSY)
    answer = send(client, parent, pdf(3))
    assert (answer.status_code, answer.json()["detail"]) == (503, document_ai.BUSY)
    assert pages_used() == 0 and client.get(url(parent)).json() == []


def test_without_a_key(client, sarvam, parent, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_API_KEY", None)
    answer = send(client, parent)
    assert (answer.status_code, answer.json()["detail"]) == (503, document_ai.NOT_SET_UP)
    assert not sarvam.sent and pages_used() == 0


@pytest.mark.parametrize(
    "reading, status",
    [
        (Reading("reading"), "reading"),
        (DocumentFailed(document_ai.BUSY), "reading"),
        (Reading("failed"), "failed"),
        (Reading("done", result={}, annotations={}), "failed"),
        (Reading("done", result={"medicines": "nonsense"}, annotations={"medicines": 3}), "failed"),
    ],
)
def test_how_reading_can_go(client, sarvam, parent, reading, status):
    sarvam.reading = reading
    assert read(client, parent)["status"] == status


def test_a_document_that_never_finishes_is_given_up_on(client, sarvam, parent, monkeypatch):
    sarvam.reading = Reading("reading")
    sent = send(client, parent).json()
    later = utc_now() + timedelta(minutes=16)
    monkeypatch.setattr(prescriptions, "utc_now", lambda: later)
    assert client.get(url(parent, f"/{sent['id']}")).json()["status"] == "failed"


def test_part_of_a_document_is_marked(client, sarvam, parent):
    sarvam.reading = Reading("done", partial=True, result=RESULT, annotations=ANNOTATIONS)
    assert read(client, parent)["draft"]["partial"] is True


def test_another_familys_documents_do_not_exist(client, sarvam, parent, add_parent):
    theirs = add_parent(user_id=OTHER_USER_ID)
    sibling = add_parent()
    mine = read(client, parent)
    rest = f"/{mine['id']}"
    for method, path, extra in (
        ("POST", url(theirs, "?kind=prescription"), {"content": PNG}),
        ("GET", url(theirs), {}),
        ("GET", url(theirs, rest), {}),
        ("PUT", url(theirs, f"{rest}/confirm"), {"json": {"medicines": [MEDICINE]}}),
        ("DELETE", url(theirs, rest), {}),
        # My own document, asked for through my other parent.
        ("GET", url(sibling, rest), {}),
        ("PUT", url(sibling, f"{rest}/confirm"), {"json": {"medicines": [MEDICINE]}}),
        ("DELETE", url(sibling, rest), {}),
    ):
        expected = 403 if theirs["id"] in path else 404  # as for every other parent endpoint
        assert client.request(method, path, **extra).status_code == expected, (method, path)
    assert len(sarvam.sent) == 1 and client.get(url(parent)).json() == [mine]
    anonymous = {"Authorization": ""}
    assert client.get(url(parent), headers=anonymous).status_code == 401


def test_deleting_the_account_leaves_nothing(client, sarvam, parent):
    confirm(client, parent, read(client, parent), medicines=[MEDICINE])
    assert client.delete("/api/user/account").status_code in (200, 204)
    for table in ("prescriptions", "care_reminders", "document_usage"):
        assert asyncio.run(database.execute(database.table(table).select("*"))).data == []


def test_nothing_that_was_read_is_logged(client, sarvam, parent):
    seen = []
    sink = database.logger.add(seen.append, level="DEBUG")
    try:
        confirm(client, parent, read(client, parent), medicines=[MEDICINE])
        send(client, parent, b"%PDF-1.7 but damaged")
    finally:
        database.logger.remove(sink)
    assert not any(word in "".join(map(str, seen)) for word in ("Metformin", "job-1", "sugar"))
