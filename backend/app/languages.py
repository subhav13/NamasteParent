"""The languages a parent is called in and the family reads. The one list in the backend.

`frontend/src/lib/languages.ts` repeats the codes and labels; a test compares the two.
"""

from typing import NamedTuple

from config import settings


class Language(NamedTuple):
    code: str  # what we store and send, unless a service spells it differently
    name: str  # in English
    native: str  # in its own script


CALL_LANGUAGES = {
    language.code: language
    for language in (
        Language("hi-IN", "Hindi", "हिन्दी"),
        Language("bn-IN", "Bengali", "বাংলা"),
        Language("ta-IN", "Tamil", "தமிழ்"),
        Language("te-IN", "Telugu", "తెలుగు"),
        Language("mr-IN", "Marathi", "मराठी"),
        Language("gu-IN", "Gujarati", "ગુજરાતી"),
        Language("kn-IN", "Kannada", "ಕನ್ನಡ"),
        Language("ml-IN", "Malayalam", "മലയാളം"),
        Language("pa-IN", "Punjabi", "ਪੰਜਾਬੀ"),
        Language("od-IN", "Odia", "ଓଡ଼ିଆ"),
    )
}
# The family may also read in English, which is not offered for calls.
READING_LANGUAGES = {**CALL_LANGUAGES, "en-IN": Language("en-IN", "English", "English")}
DEFAULT_CALL_LANGUAGE = "hi-IN"
DEFAULT_READING_LANGUAGE = "en-IN"


# Where a service spells a code another way. Realtime speech to text, Dictate and dubbing ask for
# `or-IN` for Odia; translation and speech ask for `od-IN`. A wrong code is not refused: it
# comes back as nonsense.
OR_IN = {"od-IN": "or-IN"}


def with_or_in(code: str) -> str:
    """The code as speech to text, Dictate and dubbing spell it."""
    return OR_IN.get(code, code)


def call_language(stored: str | None) -> str:
    """The language a parent is called in: their own, else SARVAM_LANGUAGE, else Hindi."""
    for code in (stored, settings.SARVAM_LANGUAGE):
        if code in CALL_LANGUAGES:
            return code
    return DEFAULT_CALL_LANGUAGE


def reading_language(stored: str | None) -> str:
    return stored if stored in READING_LANGUAGES else DEFAULT_READING_LANGUAGE
