"""The opt-in whole-call check, run against the stand-in so that it cannot quietly stop working."""

import importlib.util
import json
import sys
import wave
from pathlib import Path

import pytest
from fakes import LoudnessVAD, text_reply
from piopiy.audio.vad.vad_analyzer import VADParams
from piopiy.transports.base_transport import TransportParams

from app import database, languages
from app.services import llm_json, sarvam_translate
from app.voice import agent, hangup

SCRIPTS = Path(__file__).parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("check_calls_live", SCRIPTS / "check_calls_live.py")
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)

PERSON = {
    "id": "sunita",
    "name": "Sunita",
    "child_name": "Ravi",
    "phone_number": "+919999900001",
    "language": "hi-IN",
    "calls": [{"lines": ["I am fine.", "Goodbye."], "days_ago": 1, "at": "10:30"}],
}


@pytest.fixture
def service(sarvam, db_backend, monkeypatch):
    """The stand-in for all of Sarvam, a real empty database, and no phone."""
    live.replace_the_phone(monkeypatch.setattr)
    monkeypatch.setattr(database, "_backend", db_backend)
    monkeypatch.setattr(live, "SCRIPTS", {"hi-IN": "\u0900-\u097f"})
    monkeypatch.setattr(agent, "transport_params", lambda provider: _params())
    sarvam.reply_audio = b"\x11\x01" * 9600  # long enough for the voice detector
    sarvam.llm_replies = [text_reply("अच्छा, और बताइए।"), text_reply("ठीक है, नमस्ते।")]

    async def write(system, prompt, schema):
        if schema is live.Reply:
            return live.Reply(reply="मैं ठीक हूँ।")
        if schema is live.Named:
            return live.Named(medicines=["Amlodipin tablet"])
        if "summary" in schema.model_fields:
            fields = {n: f.default_factory() if f.default_factory else f.default
                      for n, f in schema.model_fields.items() if not f.is_required()}
            return schema(
                **fields | {"summary": "Sunita is fine and slept well.", "concerns": ["knee pain"]},
                medicines=[{"name": "Amlodipine", "answer": "took it"}],
            )
        return schema.model_construct()

    async def translate(text, source, target):
        return f"अनुवाद {text}" if target == "hi-IN" else f"[{target}] {text}"

    monkeypatch.setattr(llm_json, "_sarvam", write)
    monkeypatch.setattr(sarvam_translate, "translate", translate)
    return sarvam


def _params() -> TransportParams:
    detector = VADParams(stop_secs=0.7, start_secs=0.2, min_volume=0.0)
    return TransportParams(
        audio_in_enabled=True,
        audio_out_enabled=True,
        audio_in_sample_rate=16000,
        audio_out_sample_rate=24000,
        vad_analyzer=LoudnessVAD(params=detector),
    )


async def test_a_call_is_held_measured_and_saved(service, tmp_path, capsys):
    [result] = await live.run([PERSON], 1, tmp_path)
    assert "error" not in result, result["error"]
    assert result["checks"]["heard every line"] and result["checks"]["answered every line"]
    assert result["checks"]["completed"] and result["checks"]["note in English"]
    assert len(result["replies_ms"]) == 2 and min(result["replies_ms"]) > 0

    saved = json.loads((tmp_path / "demo.json").read_text())
    [person] = saved["people"]
    [call] = person["calls"]
    assert person["name"] == "Sunita" and (call["days_ago"], call["at"]) == (1, "10:30")
    assert "User: मैंने breakfast कर लिया" in call["transcript"]
    assert "knee pain" in call["log"]["summary"] and "not verified" in call["log"]["summary"]
    # "Took it" in the note is not enough: no closed yes to our own question showed it.
    assert not call["log"].get("medicines_taken") and call["trend"]["concerns_count"] == 1
    # Never label a protected English note as a successful translation.
    assert call["translations"] == {}
    assert call["log"]["concerns"] == ["knee pain"]
    assert result["checks"]["protected note kept in English"]
    with wave.open(str(tmp_path / "sunita-1.wav")) as audio:
        assert audio.getframerate() == 24000
        assert abs(audio.getnframes() / 24000 - call["seconds"]) <= 1
        assert any(audio.readframes(audio.getnframes()))
    assert "Note: Asha spoke with Sunita" in capsys.readouterr().out


async def test_a_confirmed_medicine_must_be_named_by_the_companion(service):
    calls = [
        {"at": "10:15", "lines": ["Goodbye."], "reminders": [{"title": title, "slots": ["after_breakfast"]}]}
        for title in ("Amlodipine", "Metformin")
    ]
    results = await live.run([PERSON | {"calls": calls}], 2)
    check = "asked about each medicine by name"
    assert [r["checks"][check] for r in results] == [True, False]
    # The model is told no name: our own question carries it.
    told = [str(r["body"]["messages"][0]) for r in service.llm_requests]
    assert told and not any(name in t for name in ("Amlodipine", "Metformin") for t in told)


async def test_one_person_can_have_several_calls(service):
    first, second = [{"lines": ["Goodbye."]}, {"lines": ["Goodbye."]}]
    results = await live.run([PERSON | {"calls": [first, second]}], 2)
    assert [r["log"]["status"] for r in results] == ["completed"] * 2


async def test_a_call_that_breaks_is_reported_as_failed(service, monkeypatch, capsys):
    async def no_words(self, line):
        raise RuntimeError("no words")

    monkeypatch.setattr(live.Conversation, "_words", no_words)
    results = await live.run([PERSON], 1)
    assert not live.passed(results[0]) and "no words" in capsys.readouterr().out
    assert live.summary(results).startswith("0 of 1 calls passed")


def test_it_cannot_ring_anyone(service):
    assert agent.TelecmiTransport is live.Line and hangup.RestClient is live.NoPhone
    assert live.settings.PIOPIY_API_TOKEN is None


def test_the_ninety_percent_figure_covers_ninety_percent():
    result = {"greeting_ms": 200, "replies_ms": [*range(100, 1100, 100), None], "checks": {}}
    text = live.summary([result])
    assert "median 550 ms" in text and "90% within 900 ms (10 replies)" in text


def test_every_parent_sounds_different_from_the_companion():
    from app.voice.sarvam_bot import speech_settings

    listed = json.loads((Path(__file__).parents[1] / "fixtures" / "sarvam_lists.json").read_text())
    for code in languages.CALL_LANGUAGES:
        voice = live.PARENT_VOICES[code]
        assert voice in listed["tts_speaker"] and voice != speech_settings({"language": code})[2]
