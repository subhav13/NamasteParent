"""The opt-in live check, run against the stand-in so that it cannot quietly stop working."""

import importlib.util
import wave
from pathlib import Path

SCRIPT = Path(__file__).parents[3] / "scripts" / "check_languages_live.py"
spec = importlib.util.spec_from_file_location("check_languages_live", SCRIPT)
live_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_check)


async def test_each_language_is_spoken_and_heard(sarvam, monkeypatch, tmp_path, capsys):
    async def translate(text, source, target):
        return f"[{target}] {text}"

    monkeypatch.setattr(live_check.sarvam_translate, "translate", translate)
    assert await live_check.check(["hi-IN", "od-IN"], tmp_path) == 0

    with wave.open(str(tmp_path / "greeting-od-IN.wav")) as audio:
        assert audio.getframerate() == 16000 and audio.getnframes() > 0
    asked = [c["query"]["language_code"] for c in sarvam.stt_connections]
    assert asked == ["hi-IN", "or-IN"]
    voices = [m["data"]["speaker"] for m in sarvam.tts_messages if m["type"] == "config"]
    assert voices == ["ishita_enhi_companion", "rashmita_or_companion"]
    assert f"heard:      {sarvam.transcript}" in capsys.readouterr().out


async def test_a_refusal_is_reported_and_the_rest_still_run(sarvam, monkeypatch, tmp_path):
    async def translate(text, source, target):
        if target == "ta-IN":
            raise live_check.sarvam_translate.TranslationFailed("no")
        return text

    monkeypatch.setattr(live_check.sarvam_translate, "translate", translate)
    assert await live_check.check(["ta-IN", "bn-IN"], tmp_path) == 1
    assert (tmp_path / "greeting-bn-IN.wav").exists()
