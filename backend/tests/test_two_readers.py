"""Two readers of one photo, through the API and a real database: what each line is marked, what
the family must answer before it is confirmed, and that the second reader can add nothing."""

import asyncio
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_prescriptions import PNG, confirm, pages_used, parent, pdf, read, reminders, sarvam, send, url  # noqa: F401

from app import database
from app.services import comparison, document_ai, prescriptions, second_reader
from app.services.document_ai import DocumentFailed, Reading
from app.utils.scheduling import utc_now
from config import settings
from main import app

METFORMIN = {"name": "Metformin", "strength": "500 mg", "frequency": "1-0-1", "food": "After food", "duration": "30 days"}
AMLODIPINE = {"name": "Amlodipine", "strength": "5 mg", "frequency": "OD", "food": "After food", "duration": "30 days"}
PARACETAMOL = {"name": "Paracetamol", "strength": "650 mg", "frequency": "SOS", "food": "After food", "duration": "5 days"}
FIRST = [METFORMIN, AMLODIPINE, PARACETAMOL]
# The second reader: agrees on the first line, reads a different strength on the second, does
# not see the third, and sees one of its own.
SECOND = [METFORMIN, AMLODIPINE | {"strength": "50 mg"}, {**AMLODIPINE, "name": "Telma", "strength": "40 mg"}]

CONFIRMED = {"name": "Metformin", "strength": "500 mg", "slots": ["after_breakfast", "after_dinner"], "days": 30}
CHOSEN = {"name": "Amlodipine", "strength": "50 mg", "slots": ["after_breakfast"], "days": 30}
ANSWERED = [{"row": 1, "choice": "second"}, {"row": 2, "choice": "checked"}]


@pytest.fixture
def two(sarvam):
    """A page both readers read, and do not agree on."""
    sarvam.reading = Reading("done", result={"medicines": FIRST}, annotations={})
    sarvam.second = [dict(row) for row in SECOND]
    return sarvam


def test_each_line_says_what_the_second_reader_made_of_it(client, two, parent):
    shown = read(client, parent)
    first, second, third = shown["draft"]["medicines"]
    assert first["check"] == "same" and "other" not in first
    assert (second["check"], second["differs"]) == ("differ", ["strength"])
    assert (second["strength"], second["other"]["strength"]) == ("5 mg", "50 mg")  # both kept
    assert second["other"]["slots"] == ["after_breakfast"]
    assert third["check"] == "only_first"
    assert shown["draft"]["second"] == {"by": "gemma4", "why_not": None, "also": ["Telma"]}
    assert "second_reading" not in shown  # the draft says what the family needs


def test_a_difference_has_to_be_answered(client, two, parent):
    shown = read(client, parent)
    medicines = [CONFIRMED, CHOSEN]
    for answers, named in (
        ([], "Amlodipine"),
        ([{"row": 2, "choice": "checked"}], "Amlodipine"),
        ([{"row": 1, "choice": "second"}], "Paracetamol"),
        ([{"row": 1, "choice": "checked"}, {"row": 2, "choice": "checked"}], "Amlodipine"),
        ([{"row": 1, "choice": "second"}, {"row": 2, "choice": "first"}], "Paracetamol"),
        ([{"row": 0, "choice": "second"}, {"row": 2, "choice": "checked"}], "Amlodipine"),
    ):
        answer = confirm(client, parent, shown, medicines=medicines, answers=answers)
        assert answer.status_code == 422 and named in answer.json()["detail"], answers
    assert reminders(parent) == []
    assert confirm(client, parent, shown, medicines=medicines, answers=ANSWERED).status_code == 200
    assert sorted(row["title"] for row in reminders(parent)) == ["Amlodipine", "Metformin"]


@pytest.mark.parametrize("choice", ["first", "second", "typed", "removed"])
def test_each_way_of_answering_a_difference_is_taken(client, two, parent, choice):
    shown = read(client, parent)
    answers = [{"row": 1, "choice": choice}, {"row": 2, "choice": "removed"}]
    assert confirm(client, parent, shown, medicines=[CONFIRMED], answers=answers).status_code == 200


def test_a_choice_that_means_nothing_is_refused(client, two, parent):
    shown = read(client, parent)
    answers = [{"row": 1, "choice": "both"}, {"row": 2, "choice": "checked"}]
    assert confirm(client, parent, shown, medicines=[CONFIRMED], answers=answers).status_code == 422


def test_once_confirmed_it_can_be_changed_without_answering_again(client, two, parent):
    shown = read(client, parent)
    confirmed = confirm(client, parent, shown, medicines=[CONFIRMED, CHOSEN], answers=ANSWERED).json()
    assert confirm(client, parent, confirmed, medicines=[CONFIRMED]).status_code == 200


def test_the_second_reader_adds_no_line_and_makes_no_reminder(client, two, parent):
    """Ten lines only it saw: none is a row, and none becomes a reminder."""
    two.second = FIRST + [METFORMIN | {"name": f"Invented{letter}mycin"} for letter in "abcdefghij"]
    shown = read(client, parent)
    assert [row["name"] for row in shown["draft"]["medicines"]] == ["Metformin", "Amlodipine", "Paracetamol"]
    assert len(shown["draft"]["second"]["also"]) == 10
    typed = [{"name": row["name"], "strength": row["strength"], "slots": row["slots"], "days": row["days"]}
             for row in shown["draft"]["medicines"]]
    assert confirm(client, parent, shown, medicines=typed).status_code == 200  # nothing to answer
    assert sorted(row["title"] for row in reminders(parent)) == ["Amlodipine", "Metformin", "Paracetamol"]


def test_b6_and_b12_are_two_medicines(client, two, parent):
    two.reading = Reading("done", result={"medicines": [METFORMIN | {"name": "Vitamin B6"}]}, annotations={})
    two.second = [METFORMIN | {"name": "Vitamin B12"}]
    shown = read(client, parent)
    assert [row["check"] for row in shown["draft"]["medicines"]] == ["only_first"]
    assert shown["draft"]["second"]["also"] == ["Vitamin B12"]


def test_a_second_reader_that_sees_nothing_asks_for_each_line_to_be_checked(client, two, parent):
    two.second = []
    shown = read(client, parent)
    assert [row["check"] for row in shown["draft"]["medicines"]] == ["only_first"] * 3
    assert confirm(client, parent, shown, medicines=[CONFIRMED]).status_code == 422


def test_a_pdf_is_read_once_and_says_so(client, two, parent):
    shown = read(client, parent, document=pdf(1))
    assert shown["draft"]["second"] == {"by": "gemma4", "why_not": "pdf", "also": []}
    assert all("check" not in row for row in shown["draft"]["medicines"])
    assert confirm(client, parent, shown, medicines=[CONFIRMED]).status_code == 200


def test_when_the_second_reader_fails_there_is_one_reading(client, two, parent):
    two.second = None
    shown = read(client, parent)
    assert shown["draft"]["second"]["why_not"] == "failed"
    assert all("check" not in row for row in shown["draft"]["medicines"])
    assert confirm(client, parent, shown, medicines=[CONFIRMED]).status_code == 200


def test_the_second_reader_does_not_stand_in_for_the_first(client, two, parent):
    two.reading = Reading("done", result={}, annotations={})
    assert read(client, parent)["status"] == "failed"


@pytest.mark.parametrize("kind, setting", [("lab_report", True), ("prescription", False)])
def test_who_is_not_shown_to_a_second_reader(client, two, parent, monkeypatch, kind, setting):
    monkeypatch.setattr(settings, "SECOND_READER", setting)
    two.reading = Reading("done", result={"tests": [{"name": "HbA1c", "value": "7"}], "medicines": FIRST}, annotations={})
    shown = read(client, parent, kind=kind)
    assert two.looked == [] and "second" not in shown["draft"]


def test_a_page_document_ai_refuses_is_never_shown_to_the_second_reader(client, two, parent, monkeypatch):
    """A refused page is not counted against the day, so a second reading of it would have no limit."""

    async def refused(*args):
        raise DocumentFailed(document_ai.BUSY)

    monkeypatch.setattr(document_ai, "submit", refused)
    for _ in range(3):
        assert send(client, parent).status_code == 503
    assert two.looked == [] and pages_used() == 0


def test_the_second_reader_is_given_the_page_once_document_ai_has_it(client, two, parent):
    assert send(client, parent).status_code == 202
    assert two.looked == [(PNG, "image/png")] and two.sent[0][:2] == (PNG, "image/png")
    assert client.get(url(parent)).json()[0]["status"] == "reading"


def one_reading_only(client, parent, shown, why_not):
    """The form is open on the first reading, says why there is one, and can be confirmed."""
    assert shown["status"] == "review"
    assert shown["draft"]["second"] == {"by": "gemma4", "why_not": why_not, "also": []}
    assert all("check" not in row for row in shown["draft"]["medicines"])
    assert confirm(client, parent, shown, medicines=[CONFIRMED]).status_code == 200


async def saved_rows() -> list[dict]:
    return (await database.execute(database.table("prescriptions").select("*"))).data


def test_the_page_is_saved_before_the_second_reader_is_asked(client, two, parent, monkeypatch):
    """What Document AI was paid to read is not lost by anything that happens afterwards."""
    while_reading = []

    async def look(document, media_type):
        (row,) = await saved_rows()
        while_reading.append((row["status"], row["job_id"], row["second_reading"]["why_not"]))
        return second_reader.Reading("gemma4", medicines=SECOND)

    monkeypatch.setattr(second_reader, "read", look)
    shown = read(client, parent)
    assert while_reading == [("reading", "job-1", "waiting")]
    assert shown["draft"]["medicines"][1]["check"] == "differ"  # and what it saw was kept


def test_the_upload_is_answered_before_the_second_reader_is_asked(client, two, parent, monkeypatch):
    events = []

    async def look(document, media_type):
        events.append("second reader asked")
        return second_reader.Reading("gemma4", medicines=SECOND)

    async def noting(scope, receive, send):
        async def noted(message):
            if message["type"] == "http.response.body" and not message.get("more_body"):
                events.append("upload answered")
            await send(message)

        await app(scope, receive, noted)

    monkeypatch.setattr(second_reader, "read", look)
    assert send(TestClient(noting, headers=client.headers), parent).status_code == 202
    assert events == ["upload answered", "second reader asked"]


def test_a_restart_between_the_two_leaves_one_reading_to_confirm(client, two, parent, monkeypatch):
    async def never_ran(row_id, document, form):
        pass  # the server stopped here

    monkeypatch.setattr(prescriptions, "_read_again", never_ran)
    sent = send(client, parent).json()
    asked = []
    check = document_ai.check

    async def noted(job_id):
        asked.append(job_id)
        return await check(job_id)

    monkeypatch.setattr(document_ai, "check", noted)
    waiting = client.get(url(parent, f"/{sent['id']}")).json()
    assert (waiting["status"], waiting["draft"], asked) == ("reading", None, [])
    later = utc_now() + timedelta(seconds=second_reader.TIMEOUT_SECONDS + prescriptions.SAVE_SECONDS + 1)
    monkeypatch.setattr(prescriptions, "utc_now", lambda: later)
    one_reading_only(client, parent, client.get(url(parent, f"/{sent['id']}")).json(), "late")


def test_a_second_reading_that_comes_too_late_changes_nothing(client, two, parent, monkeypatch):
    held = []

    async def hold(row_id, document, form):
        held.append((row_id, document, form))

    again = prescriptions._read_again
    monkeypatch.setattr(prescriptions, "_read_again", hold)
    sent = send(client, parent).json()
    monkeypatch.setattr(prescriptions, "utc_now", lambda: utc_now() + timedelta(minutes=1))
    shown = client.get(url(parent, f"/{sent['id']}")).json()
    assert shown["draft"]["second"]["why_not"] == "late"
    asyncio.run(again(*held[0]))
    assert client.get(url(parent, f"/{sent['id']}")).json() == shown


@pytest.mark.parametrize("error", [ZeroDivisionError, RecursionError, KeyError])
def test_an_error_in_the_rules_never_leaves_a_page_being_read(client, two, parent, monkeypatch, error):
    def broken(first, second):
        raise error("in the rules")

    monkeypatch.setattr(comparison, "compare", broken)
    one_reading_only(client, parent, read(client, parent), "failed")
