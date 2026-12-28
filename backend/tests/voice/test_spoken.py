"""The wording of the ten call languages."""

import unicodedata
from datetime import datetime, timezone

import pytest
from fakes import LISTS, FakeTransport

from app import languages
from app.voice import spoken
from app.voice.gemini_live_bot import GeminiLiveService, build_gemini_pipeline
from app.voice.prompts import build_greeting, build_system_prompt
from app.voice.session import CallSession
from app.voice.tools import TOOLS
from config import settings

SCRIPTS = {
    "hi-IN": "DEVANAGARI",
    "bn-IN": "BENGALI",
    "ta-IN": "TAMIL",
    "te-IN": "TELUGU",
    "mr-IN": "DEVANAGARI",
    "gu-IN": "GUJARATI",
    "kn-IN": "KANNADA",
    "ml-IN": "MALAYALAM",
    "pa-IN": "GURMUKHI",
    "od-IN": "ORIYA",
}
LINES = (
    "hello",
    "hello_unnamed",
    "intro",
    "on_behalf",
    "on_behalf_unnamed",
    "your_child",
    "recording",
    "how_are_you",
    "retry",
    "line_trouble",
    "goodbye",
    "ask_doctor",
    "thanks",
)


def scripts_used(text: str) -> set[str]:
    """The scripts of the letters and vowel signs in a line, leaving English words aside."""
    names = {
        unicodedata.name(char).split()[0]
        for char in text
        if unicodedata.category(char)[0] in "LM"
    }
    return names - {"LATIN", "ZERO"}  # Malayalam and others use zero-width joiners


def test_there_is_wording_for_every_call_language_and_no_other():
    assert list(spoken.SPOKEN) == list(languages.CALL_LANGUAGES)


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
def test_each_line_is_written_in_its_own_script(code):
    pack = spoken.SPOKEN[code]
    for name in LINES:
        assert scripts_used(getattr(pack, name)) == {SCRIPTS[code]}, name


def test_every_voice_is_one_sarvam_lists():
    for code, pack in spoken.SPOKEN.items():
        assert pack.voice in LISTS["tts_speaker"], code
    assert set(languages.CALL_LANGUAGES) <= set(LISTS["tts_language_code"])


@pytest.mark.parametrize("code", list(languages.CALL_LANGUAGES))
def test_the_greeting_says_who_is_calling_and_that_it_is_an_ai(code):
    context = {"language": code, "name": "Sunita", "child_name": "Ravi"}
    greeting = build_greeting(context)
    assert "Sunita" in greeting and "Ravi" in greeting
    assert "Asha" in greeting and "AI assistant" in greeting
    assert "{" not in greeting and "record" not in greeting
    recorded = build_greeting({**context, "allow_audio_recording": True})
    assert spoken.SPOKEN[code].recording in recorded

    unnamed = build_greeting({"language": code})
    assert "{" not in unnamed and "Ravi" not in unnamed
    assert spoken.SPOKEN[code].on_behalf_unnamed in unnamed


def test_the_hindi_wording_is_the_one_calls_have_always_used():
    context = {"name": "Sunita", "child_name": "Ravi", "allow_audio_recording": True}
    assert build_greeting(context) == (
        "नमस्ते Sunita जी! मैं Asha हूँ, एक AI assistant, और Ravi की तरफ़ से आपका हाल-चाल पूछने के "
        "लिए call कर रही हूँ। यह call record हो रही है। आप कैसे हैं?"
    )
    assert build_greeting({}) == (
        "नमस्ते जी! मैं Asha हूँ, एक AI assistant, और आपके बच्चे की तरफ़ से आपका हाल-चाल पूछने के "
        "लिए call कर रही हूँ। आप कैसे हैं?"
    )
    prompt = build_system_prompt({}, datetime(2026, 1, 1, tzinfo=timezone.utc))
    for rule in (
        "- Natural Hinglish. Write Hindi words in Devanagari and English words in Latin script.\n",
        "- Be respectful: use आप and जी. Use feminine verb forms for yourself.\n",
    ):
        assert rule in prompt
    assert "आपके बच्चे" in prompt


@pytest.mark.parametrize(
    "code, gemini_code", [("ta-IN", "ta-IN"), ("bn-IN", "bn-IN"), ("od-IN", "hi-IN")]
)
def test_the_gemini_fallback_is_told_the_language(monkeypatch, code, gemini_code):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    session = CallSession("call-1", "log-1", {"language": code})
    voice = build_gemini_pipeline(session, FakeTransport())
    processors = voice.task._pipeline.processors[1].processors
    llm = next(p for p in processors if isinstance(p, GeminiLiveService))
    assert llm._settings["language"] == gemini_code
    assert spoken.SPOKEN[code].style in llm._system_instruction_from_init


def test_live_answers_are_asked_for_in_english():
    described = {
        (tool.name, name): spec.get("description", "")
        for tool in TOOLS.standard_tools
        for name, spec in tool.properties.items()
    }
    for field in (("report_health_metric", "details"), ("schedule_busy_callback", "reason"),
                  ("report_emergency", "reason")):
        assert "English" in described[field]
