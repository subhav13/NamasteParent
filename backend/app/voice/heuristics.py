"""Small pure rules used by the voice runtime and the backend."""

import re
from datetime import datetime, timedelta

DEFAULT_DELAY_MINUTES = 30
MIN_DELAY_MINUTES = 5
MAX_DELAY_MINUTES = 120

# Only wording that a recorded announcement uses. A parent saying "phone switched off tha"
# or "baad mein call karna" must never match.
_CARRIER_PATTERNS = (
    r"the (person|number|subscriber|customer) you (are (calling|trying to reach)|have (dial(l)?ed|called))",
    r"(leave|record) (a |your )?(message|name and number).{0,20}after the (tone|beep)",
    r"please (leave|record) (a|your) (message|name)",
    r"you have reached the (voice ?mail|mail ?box)",
    r"(voice ?mail|mail ?box) (is full|has not been set up)",
    r"forwarded to (a |the )?voice ?mail",
    r"is currently (switched off|not reachable|unreachable|out of (the )?coverage|busy on another call)",
    r"all circuits are busy",
    r"call cannot be completed as dial(l)?ed",
    r"when you have finished recording",
    r"aap jis (vyakti|number) (se|ko)",
    r"(aapke dwara )?dial kiya (gaya|hua) number",
    r"beep ke baad (apna )?(sandesh|message)",
    r"sandesh (chhodein|chodein|darj karein)",
    r"(yeh|ye) number .{0,30}(switched off|seva mein nahi|uplabdh nahi|pahunch se bahar)",
    r"आप जिस (व्यक्ति|नंबर|number) (से|को)",
    r"डायल किया (गया|हुआ) (नंबर|number)",
    r"(बीप|टोन) के बाद (अपना )?(संदेश|मैसेज|message)",
    r"(यह|ये) (नंबर|number) .{0,30}(स्विच ऑफ|switched off|बंद है|सेवा में नहीं|उपलब्ध नहीं|पहुं?च से बाहर)",
)
_CARRIER = re.compile("|".join(_CARRIER_PATTERNS), re.IGNORECASE | re.DOTALL)

_RECORD = r"(?:record(?:ing)?|रिक[ॉा]र्ड(?:िंग)?)"
_REFUSAL = re.compile(
    rf"(?:don'?t|do not|stop|no|mat|मत|ना) {_RECORD}"
    rf"|{_RECORD} (?:mat|band|nahi (?:kar|chahiye)|na (?:kar|ki)|मत|बंद|ना |नहीं (?:कर|चाहिए))",
    re.IGNORECASE,
)


def is_carrier_recording(text: str) -> bool:
    """True when the text is a network announcement or voicemail greeting."""
    return bool(_CARRIER.search(text or ""))


def has_recording_refusal(text: str) -> bool:
    """True when the speaker asks not to be recorded."""
    return bool(_REFUSAL.search(text or ""))


def normalize_delay_minutes(delay_minutes: object) -> int:
    try:
        value = int(delay_minutes)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_DELAY_MINUTES
    return max(MIN_DELAY_MINUTES, min(value, MAX_DELAY_MINUTES))


def crosses_midnight(now_local: datetime, minutes: int) -> bool:
    return (now_local + timedelta(minutes=minutes)).date() > now_local.date()


def already_rescheduled_today(call_logs: list) -> bool:
    """`call_logs` must already be limited to today's calls."""
    return any(
        isinstance(log.get("extracted_data"), dict)
        and log["extracted_data"].get("dynamic_reschedule")
        for log in call_logs
    )
