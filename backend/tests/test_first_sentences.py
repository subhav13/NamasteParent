"""The script that fills the table of first sentences, with stand-ins for Sarvam."""

import importlib.util
import json
import shutil
import wave
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_first_sentences.py"
# A letter of each script, so that a stand-in's answer passes the script check.
LETTERS = {
    "hi-IN": "क", "bn-IN": "ক", "ta-IN": "க", "te-IN": "క", "mr-IN": "क",
    "gu-IN": "ક", "kn-IN": "ಕ", "ml-IN": "ക", "pa-IN": "ਕ", "od-IN": "କ",
}


@pytest.fixture
def build(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("build_first_sentences", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("TABLE", "DATA"):
        original = getattr(module, name)
        monkeypatch.setattr(module, name, Path(shutil.copy(original, tmp_path / original.name)))
    monkeypatch.setattr(module, "SOUNDS", tmp_path)
    monkeypatch.setattr(module.settings, "SARVAM_API_KEY", "a-test-key")
    module.asked = []

    async def translate(text, source, target):
        module.asked.append(("translate", target))
        return LETTERS[target]

    async def transliterate(text, source):
        module.asked.append(("letters", source))
        return "ka"

    async def speak(text, code, voice):
        module.asked.append(("speak", code))
        return b"\x01\x00" * 160

    monkeypatch.setattr(module.sarvam_translate, "translate", translate)
    monkeypatch.setattr(module.sarvam_transliterate, "transliterate", transliterate)
    monkeypatch.setattr(module.speech, "speak", speak)
    return module


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_dry_run_asks_for_nothing_and_writes_nothing(build, capsys):
    before = build.TABLE.read_text(), build.DATA.read_text()
    assert build.main(["--demo", "--dry-run"]) == 0
    assert build.asked == [] and (build.TABLE.read_text(), build.DATA.read_text()) == before
    assert "characters to send" in capsys.readouterr().out


def test_the_demo_gets_its_letters_and_sunitas_two_sentences_spoken(build):
    before = read(build.TABLE)
    assert build.main(["--demo"]) == 0
    table, data = read(build.TABLE), read(build.DATA)
    assert table["breakfast-before"]["od-IN"] == {"text": "କ", "source": "sarvam", "latin": "ka"}
    # What was there is untouched, and only gains its letters and its sound.
    kept = table["knee-stairs"]["hi-IN"]
    assert kept["text"] == before["knee-stairs"]["hi-IN"]["text"] and kept["source"] == "recorded"
    assert kept["sound"] == "say-knee-stairs-hi-IN.wav"
    with wave.open(str(build.SOUNDS / kept["sound"])) as audio:
        assert audio.getframerate() == 16000 and audio.getnframes() == 160
    calls = {call["key"]: call for person in data["people"] for call in person["calls"]}
    assert calls["sunita-3"]["log"]["family_line"]["latin"] == "ka"
    assert calls["basanti-1"]["asked"]["latin"] == "ka"
    assert all(entry["latin"] == "ka" for entry in calls["sunita-1"]["log"]["evidence"] if entry["line"] is not None)
    # Run again, nothing is missing and nothing is paid for twice.
    build.asked.clear()
    assert build.main(["--demo"]) == 0 and build.asked == []


def test_the_whole_table_is_filled_in_ten_languages(build):
    assert build.main([]) == 0
    table = read(build.TABLE)
    assert len(table) == 25
    # All but the one that a person has to write.
    missing = {(key, code) for key, row in table.items() for code in LETTERS if code not in row}
    assert missing == build.HELD == {("knee-stairs", "kn-IN")}
    assert all(set(row) <= {"en", *LETTERS} and row["od-IN"]["latin"] for row in table.values())


def test_an_answer_in_another_script_is_left_out_and_reported(build, monkeypatch, capsys):
    async def mixed(text, source, target):
        return "क क" if target != "bn-IN" else "ক च"

    monkeypatch.setattr(build.sarvam_translate, "translate", mixed)
    monkeypatch.setattr(build, "EDGE", [("visit", "bn-IN")])
    assert build.main(["--demo"]) == 1
    assert "bn-IN" not in read(build.TABLE)["visit"]
    assert "LEFT OUT visit in bn-IN" in capsys.readouterr().out
