"""The language list: what calls and reading offer, and what a parent without one gets."""

import unicodedata

import pytest

from app import languages
from config import settings

TEN = [
    "hi-IN", "bn-IN", "ta-IN", "te-IN", "mr-IN",
    "gu-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN",
]


def test_ten_languages_for_calls_and_english_as_well_for_reading():
    assert list(languages.CALL_LANGUAGES) == TEN
    assert list(languages.READING_LANGUAGES) == [*TEN, "en-IN"]


def test_each_language_is_named_in_its_own_script():
    scripts = {
        "hi-IN": "DEVANAGARI", "bn-IN": "BENGALI", "ta-IN": "TAMIL", "te-IN": "TELUGU",
        "mr-IN": "DEVANAGARI", "gu-IN": "GUJARATI", "kn-IN": "KANNADA", "ml-IN": "MALAYALAM",
        "pa-IN": "GURMUKHI", "od-IN": "ORIYA",
    }
    for code, language in languages.CALL_LANGUAGES.items():
        assert {unicodedata.name(c).split()[0] for c in language.native} == {scripts[code]}, code


@pytest.mark.parametrize(
    "stored,server,expected",
    [
        ("ta-IN", "bn-IN", "ta-IN"),
        (None, "bn-IN", "bn-IN"),
        (None, "auto", "hi-IN"),
        (None, "en-IN", "hi-IN"),
        ("fr-FR", "hi-IN", "hi-IN"),
    ],
)
def test_the_language_of_a_call(monkeypatch, stored, server, expected):
    monkeypatch.setattr(settings, "SARVAM_LANGUAGE", server)
    assert languages.call_language(stored) == expected


@pytest.mark.parametrize("stored,expected", [(None, "en-IN"), ("ta-IN", "ta-IN"), ("xx", "en-IN")])
def test_the_language_the_family_reads(stored, expected):
    assert languages.reading_language(stored) == expected
