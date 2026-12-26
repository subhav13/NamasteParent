"""The maintainer's Dictate check, with Sarvam stood in for: it spends nothing until told to, and
keeps the demo's sample only when the two notes come out as the demo shows them."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from app import languages
from app.services import dictation, questions, speech
from config import settings

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_dictate_live", REPO / "scripts" / "check_dictate_live.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


@pytest.fixture
def sarvam(monkeypatch, tmp_path):
    """Bulbul gives two seconds of silence, Dictate writes down what Bulbul was given."""
    spoken: list[str] = []
    state = type("State", (), {"spoken": spoken, "refused_passes": False})()

    async def speak(text, code, voice):
        spoken.append(text)
        return bytes(2 * speech.SAMPLE_RATE * 2)

    async def dictate(audio, media_type, language, names):
        assert (media_type, names) == ("audio/wav", script.NAMES)
        said = spoken[-1]
        if said == script.REFUSED and state.refused_passes:
            said = "tell her to rest"
        return dictation.Heard(said, said, [("Sunitha", "Sunita")], ["Did the physio come?"])

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(speech, "speak", speak)
    monkeypatch.setattr(dictation, "dictate", dictate)
    demo = tmp_path / "dictate.json"
    shutil.copy(script.DEMO, demo)
    monkeypatch.setattr(script, "DEMO", demo)
    monkeypatch.setattr(script, "SOUND", tmp_path / "voice-note.wav")
    state.demo, state.sound = demo, tmp_path / "voice-note.wav"
    return state


def run(monkeypatch, tmp_path, answer: str, *args: str) -> int:
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    return script.main([*args, "--out", str(tmp_path / "audio")])


def test_there_is_a_note_in_every_language_and_the_gate_takes_each():
    assert set(script.NOTES) == set(languages.READING_LANGUAGES)
    assert not questions.refused([*script.NOTES.values(), script.SAMPLE], [])
    assert questions.refused([script.REFUSED], [])
    assert script.estimate() < 2.5


def test_the_demo_shows_the_two_notes_the_script_sends():
    exhibit = json.loads(script.DEMO.read_text(encoding="utf-8"))
    assert exhibit["note"]["said"] == script.SAMPLE and exhibit["refused"]["said"] == script.REFUSED
    assert exhibit["refused"]["reason"] == questions.reason("female")
    assert exhibit["kept"] == exhibit["note"]["questions"][:2]


def test_nothing_is_sent_without_a_yes(sarvam, monkeypatch, tmp_path, capsys):
    assert run(monkeypatch, tmp_path, "") == 0
    assert sarvam.spoken == [] and "Nothing was sent." in capsys.readouterr().out


def test_audio_is_never_written_inside_the_repository(sarvam, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    with pytest.raises(SystemExit, match="outside the repository"):
        script.main(["--out", str(REPO / "audio")])
    assert sarvam.spoken == []


def test_a_run_prints_every_note_and_changes_no_file(sarvam, monkeypatch, tmp_path, capsys):
    before = sarvam.demo.read_text()
    assert run(monkeypatch, tmp_path, "yes") == 0
    assert len(sarvam.spoken) == len(script.NOTES) + 2
    assert "11 of 11 notes went through" in capsys.readouterr().out
    assert sarvam.demo.read_text() == before and not sarvam.sound.exists()


def test_save_demo_keeps_the_answer_the_sound_and_who_gave_it(sarvam, monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "yes", "--save-demo") == 0
    exhibit = json.loads(sarvam.demo.read_text(encoding="utf-8"))
    assert exhibit["by"] == "dictate-v1" and exhibit["on"]
    assert exhibit["sound"] == "voice-note.wav" and exhibit["sound_seconds"] == 2.0
    assert exhibit["note"]["changed"] == [{"heard": "Sunitha", "wrote": "Sunita"}]
    assert sarvam.sound.read_bytes()[:4] == b"RIFF"


def test_nothing_is_kept_if_the_gate_lets_the_tablet_through(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.refused_passes = True
    before = sarvam.demo.read_text()
    assert run(monkeypatch, tmp_path, "yes", "--save-demo") == 1
    assert sarvam.demo.read_text() == before and not sarvam.sound.exists()
    assert "nothing was saved" in capsys.readouterr().out
