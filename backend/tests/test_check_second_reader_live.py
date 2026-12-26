"""The maintainer's second-reader check, with Sarvam and the browser stood in for: it spends nothing
until told to, and keeps the demo's second reading only when a model really gave one."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from app.services import second_reader
from config import settings

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_second_reader_live", REPO / "scripts" / "check_second_reader_live.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

FIELDS = ("name", "strength", "frequency", "food", "duration")


def _rows(name: str) -> list[dict]:
    return [dict(zip(FIELDS, row)) for row in script.check_documents_live.DOCUMENTS[name][3]]


@pytest.fixture
def sarvam(monkeypatch, tmp_path):
    """Pages are drawn as their own names, and both models read what is written on them."""
    sent: list[tuple[str, str]] = []
    state = type("State", (), {"sent": sent, "demo_answer": _rows("demo"), "why_not": None})()

    def draw(names, out, pictures):
        assert pictures, "the second reader reads pictures only"
        drawn = {}
        for name in names:
            drawn[name] = out / f"{name}.png"
            drawn[name].write_bytes(name.encode())
        return drawn

    async def read(document, media_type):
        model = settings.SARVAM_SECOND_READER_MODEL
        name = "demo" if document == script.DEMO_PICTURE.read_bytes() else document.decode()
        sent.append((model, name))
        assert media_type == "image/png"
        if state.why_not:
            return second_reader.Reading(model, why_not=state.why_not)
        rows = state.demo_answer if name == "demo" else _rows(name)
        return second_reader.Reading(model, medicines=rows)

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(settings, "SARVAM_SECOND_READER_MODEL", "gemma4")
    monkeypatch.setattr(script.check_documents_live, "draw", draw)
    monkeypatch.setattr(second_reader, "read", read)
    state.demo = tmp_path / "second_reading.json"
    shutil.copy(script.DEMO, state.demo)
    monkeypatch.setattr(script, "DEMO", state.demo)
    return state


def run(monkeypatch, tmp_path, answer: str, *args: str) -> int:
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    return script.main([*args, "--out", str(tmp_path / "pages")])


def test_the_price_is_small_and_said_first(sarvam, monkeypatch, tmp_path, capsys):
    likely, most = script.estimate(1)
    assert 0 < likely < 2.5 and likely < most < 5
    assert run(monkeypatch, tmp_path, "") == 0
    said = capsys.readouterr().out
    assert sarvam.sent == [] and "about ₹" in said and "Nothing was sent." in said


def test_pages_are_never_written_inside_the_repository(sarvam, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    with pytest.raises(SystemExit, match="outside the repository"):
        script.main(["--out", str(REPO / "pages")])
    assert sarvam.sent == []


def test_every_page_goes_to_both_models_and_no_file_changes(sarvam, monkeypatch, tmp_path, capsys):
    before = sarvam.demo.read_text()
    assert run(monkeypatch, tmp_path, "yes") == 0
    assert sorted(sarvam.sent) == sorted((model, page) for model in script.PRICES for page in script.PAGES)
    out = capsys.readouterr().out
    assert "gemma4, printed prescriptions: 13 of 13" in out and "0 line(s) they do not agree on" in out
    assert sarvam.demo.read_text() == before
    assert settings.SARVAM_SECOND_READER_MODEL == "gemma4"


def test_a_model_that_reads_nothing_fails_the_check_and_saves_nothing(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.why_not = "late"
    before = sarvam.demo.read_text()
    assert run(monkeypatch, tmp_path, "yes", "--save-demo") == 1
    out = capsys.readouterr().out
    assert "no reading: late" in out and "Nothing was saved." in out and sarvam.demo.read_text() == before


def test_save_demo_keeps_what_the_model_read_and_what_the_rules_make_of_it(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.demo_answer = [dict(row) for row in _rows("demo")]
    sarvam.demo_answer[2]["strength"] = "560 mg"
    assert run(monkeypatch, tmp_path, "yes", "--save-demo") == 0
    saved = json.loads(sarvam.demo.read_text(encoding="utf-8"))
    assert saved["by"] == "gemma4" and saved["on"] and saved["medicines"] == sarvam.demo_answer
    assert [row["check"] for row in saved["compared"]] == ["same", "same", "differ"]
    assert saved["compared"][2]["other"]["strength"] == "560 mg" and saved["also"] == []
    assert "Lines to settle: Paracetamol" in capsys.readouterr().out
    assert sarvam.sent[-1] == ("gemma4", "demo")
