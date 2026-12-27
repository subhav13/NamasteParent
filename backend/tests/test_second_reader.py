"""The second reader: what is sent, held to Sarvam's published request, and what it makes of each
way the answer can go. No request leaves the machine."""

import asyncio
import base64
import io
import json
import re
from pathlib import Path

import httpx
import pytest
from PIL import ExifTags, Image

from app.services import second_reader
from config import settings

SPEC = json.loads((Path(__file__).parent / "fixtures" / "second_reader.json").read_text())
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
MEDICINES = [{"name": "Metformin", "strength": "500 mg", "frequency": "1-0-1", "food": "After food",
              "duration": "30 days"}]


def answer(medicines=MEDICINES, finish="stop", content=None) -> dict:
    response = json.loads(json.dumps(SPEC["response"]))
    response["choices"][0]["finish_reason"] = finish
    response["choices"][0]["message"]["content"] = (
        content if content is not None else json.dumps({"medicines": medicines})
    )
    return response


@pytest.fixture
def sarvam(monkeypatch):
    """Stands where Sarvam's chat completions does: keeps what was asked, answers as told."""
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    state = type("State", (), {"asked": [], "status": 200, "body": answer(), "wait": 0})()

    async def handler(request: httpx.Request) -> httpx.Response:
        state.asked.append(request)
        await asyncio.sleep(state.wait)
        if isinstance(state.body, Exception):
            raise state.body
        return httpx.Response(state.status, json=state.body)

    client = httpx.AsyncClient
    monkeypatch.setattr(second_reader.httpx, "AsyncClient",
                        lambda **options: client(transport=httpx.MockTransport(handler), **options))
    return state


def read(document=PNG, media_type="image/png") -> second_reader.Reading:
    return asyncio.run(second_reader.read(document, media_type))


def test_one_request_in_the_shape_sarvam_publishes(sarvam):
    assert read().medicines == MEDICINES
    (request,) = sarvam.asked
    assert (request.method, str(request.url)) == ("POST", SPEC["url"])
    assert request.headers[SPEC["key_header"]] == "test-key"
    body = json.loads(request.content)
    assert set(body) <= set(SPEC["request_fields"])
    assert body["model"] == "gemma4" and body["model"] in SPEC["models"]
    assert body.get("reasoning_effort") in SPEC["models"][body["model"]]["reasoning_effort"]
    text, picture = body["messages"][0]["content"]
    assert [part["type"] for part in (text, picture)] == SPEC["content_part_types"]
    url = picture["image_url"]["url"]
    assert url.startswith(SPEC["image_url_prefixes"][1])
    assert base64.b64decode(url.split(",", 1)[1]) == PNG
    assert picture["image_url"]["detail"] in SPEC["image_detail"]
    shape = body["response_format"]
    assert shape["type"] == SPEC["response_format_type"]
    assert re.fullmatch(SPEC["json_schema_name_pattern"], shape["json_schema"]["name"])
    assert shape["json_schema"]["strict"] is True
    assert len(request.content) <= SPEC["max_request_bytes"] == second_reader.MAX_REQUEST_BYTES


def test_it_is_told_nothing_but_the_fixed_prompt_and_the_photo(sarvam):
    """It is never told what Document AI read: nothing of one reading can colour the other."""
    read()
    (request,) = sarvam.asked
    messages = json.loads(request.content)["messages"]
    assert len(messages) == 1
    assert [part.get("text") for part in messages[0]["content"] if part["type"] == "text"] == [second_reader.PROMPT]


def test_the_schema_asks_for_the_five_fields_and_nothing_about_the_patient():
    row = second_reader.SCHEMA["properties"]["medicines"]["items"]
    assert list(row["properties"]) == ["name", "strength", "frequency", "food", "duration"]
    assert row["required"] == list(row["properties"]) and row["additionalProperties"] is False


def test_a_thinking_model_is_asked_to_think_little(sarvam, monkeypatch):
    monkeypatch.setattr(settings, "SARVAM_SECOND_READER_MODEL", "glm5.3-flash")
    assert read().by == "glm5.3-flash"
    body = json.loads(sarvam.asked[0].content)
    assert body["reasoning_effort"] == "low" and body["reasoning_effort"] in SPEC["models"]["glm5.3-flash"]["reasoning_effort"]


def test_a_pdf_is_not_sent(sarvam):
    looked = read(b"%PDF-1.7", "application/pdf")
    assert (looked.medicines, looked.why_not) == (None, "pdf") and sarvam.asked == []


def test_a_photo_too_large_for_the_request_is_not_sent(sarvam):
    looked = read(PNG + bytes(8_000_000))  # inside the 10 MB a document may be, over it in base64
    assert (looked.medicines, looked.why_not) == (None, "too_large") and sarvam.asked == []


def test_no_answer_in_time_is_said_to_be_late(sarvam, monkeypatch):
    monkeypatch.setattr(second_reader, "TIMEOUT_SECONDS", 0.05)
    sarvam.wait = 1
    assert read().why_not == "late" and len(sarvam.asked) == 1


@pytest.mark.parametrize("change", [
    {"status": 500},
    {"status": 403},
    {"status": 302},  # a redirect is not an answer
    {"body": httpx.ConnectError("refused")},
    {"body": "not json"},
    {"body": {"choices": []}},
    {"body": answer(finish="length")},  # rows may be missing from a cut answer
    {"body": answer(content="```json {}```")},
    {"body": answer(content='{"medicines": "Metformin"}')},
    {"body": answer(content='{"medicines": [{"name": "Metformin"}]}')},
    {"body": RuntimeError("anything at all")},
])
def test_whatever_goes_wrong_there_is_no_reading_and_one_try(sarvam, change):
    for name, value in change.items():
        setattr(sarvam, name, value)
    looked = read()
    assert (looked.medicines, looked.why_not) == (None, "failed")
    assert len(sarvam.asked) == 1  # billed again if sent again


def test_more_rows_than_a_page_holds_are_cut(sarvam):
    sarvam.body = answer(MEDICINES * 100)
    assert len(read().medicines) == second_reader.MAX_ROWS


def test_neither_the_photo_nor_the_answer_is_logged(sarvam, monkeypatch):
    from app.logger import logger

    lines: list[str] = []
    sink = logger.add(lines.append, level="TRACE")
    try:
        read()
        sarvam.body = answer(content="Metformin, not JSON")
        read()
    finally:
        logger.remove(sink)
    picture = base64.b64encode(PNG).decode()
    assert lines and not any("Metformin" in line or picture in line for line in lines)


def photo(media_type: str, orientation: int | None = None) -> bytes:
    """A 60 by 40 picture with its left half black, saved as a phone would."""
    picture = Image.new("RGB", (60, 40), "white")
    picture.paste((0, 0, 0), (0, 0, 30, 40))
    note = Image.Exif()
    if orientation:
        note[ExifTags.Base.Orientation] = orientation
    out = io.BytesIO()
    picture.save(out, "JPEG" if media_type == "image/jpeg" else "PNG", exif=note)
    return out.getvalue()


def sent_picture(sarvam) -> bytes:
    url = json.loads(sarvam.asked[-1].content)["messages"][0]["content"][1]["image_url"]["url"]
    return base64.b64decode(url.split(",", 1)[1])


@pytest.mark.parametrize("media_type", ["image/jpeg", "image/png"])
def test_a_sideways_photo_is_sent_upright(sarvam, media_type):
    """As Document AI turns it: the note says a quarter turn clockwise, so the black half is on top."""
    assert read(photo(media_type, orientation=6), media_type).medicines == MEDICINES
    with Image.open(io.BytesIO(sent_picture(sarvam))) as sent:
        assert sent.size == (40, 60) and ExifTags.Base.Orientation not in sent.getexif()
        assert sum(sent.getpixel((20, 5))) < 100 and sum(sent.getpixel((20, 55))) > 600


@pytest.mark.parametrize("orientation", [None, 1])
def test_an_upright_photo_is_sent_byte_for_byte(sarvam, orientation):
    original = photo("image/jpeg", orientation)
    read(original, "image/jpeg")
    assert sent_picture(sarvam) == original


def test_a_photo_too_large_to_turn_in_memory_is_sent_as_it_is(sarvam, monkeypatch):
    monkeypatch.setattr(second_reader, "MAX_TURNED_PIXELS", 100)
    original = photo("image/jpeg", orientation=6)
    read(original, "image/jpeg")
    assert sent_picture(sarvam) == original
