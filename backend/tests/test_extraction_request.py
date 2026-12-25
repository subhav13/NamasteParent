"""The request that reads a call's transcript must not change by accident.

The order of its fields was tuned against the live model (see `summarize._extraction_fields`),
and the only way to know that a change is harmless is to try it there again. So a copy of the
request is kept, and compared byte for byte.

To replace the copy after a change that has been tried live, run this file with
`SAVE_EXTRACTION_REQUEST=1`.
"""

import json
import os
from pathlib import Path

import httpx

from app.services import llm_json
from app.services.summarize import summarize_transcript
from config import settings

SAVED = Path(__file__).parent / "fixtures" / "extraction_request.json"
ANSWER = {
    "summary": "Sunita says she slept well and ate her breakfast.",
    "medicines": [],
}


async def test_the_extraction_request_is_the_one_that_was_tried_live(monkeypatch):
    sent: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        message = {"content": json.dumps(ANSWER)}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        llm_json.httpx,
        "AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(answer), **options),
    )
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-sarvam-key")
    monkeypatch.setattr(settings, "SARVAM_EXTRACTION_MODEL", "sarvam-105b")

    await summarize_transcript(
        "Assistant: नमस्ते! आपने नाश्ता किया?\nUser: हाँ, पोहा खाया।",
        parent_name="Sunita",
        child_name="Ravi",
        medical_context="Takes a blood pressure tablet after dinner.",
        accepted_metrics={},
        language="hi-IN",
    )

    if os.environ.get("SAVE_EXTRACTION_REQUEST"):
        SAVED.write_bytes(sent[0])
    assert sent == [SAVED.read_bytes()]
