"""The dubbed moment: what is asked of Content Studio, and what comes back onto the clip's own clock.

Sarvam is a stand-in that answers as its documentation says and "dubs" by handing back the sound it
was sent, so where each turn ends up can be checked sample by sample. No request leaves the machine."""

import array
import ast
import asyncio
import importlib.util
import inspect
import io
import json
import wave
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from app.services import dubbing
from config import settings

REPO = Path(__file__).resolve().parents[2]
SPEC = json.loads((Path(__file__).parent / "fixtures" / "dubbing.json").read_text())
spec = importlib.util.spec_from_file_location("dub_demo", REPO / "scripts" / "dub_demo.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)
RATE = script.RATE


def plain_wav(sound: bytes) -> array.array:
    with wave.open(io.BytesIO(sound), "rb") as opened:
        return array.array("h", opened.readframes(opened.getnframes()))


def fake_clip(turns: list[dict]) -> array.array:
    """Silence, with a wave of its own height wherever a turn is, so each can be told apart. Like
    speech it passes through samples that are nearly nothing."""
    clip = array.array("h", bytes(2 * round(21.6 * RATE)))
    for number, turn in enumerate(turns):
        level = 3000 + 1000 * number
        for at in range(round(turn["start"] * RATE), round(turn["end"] * RATE)):
            clip[at] = (level, 10, -level, -10)[at % 4]
    return clip


def spoken(samples: array.array) -> list[tuple[float, float]]:
    """The stretches of sound between silences of half a second or more, in seconds."""
    found, start, quiet = [], None, 0
    for at, value in enumerate(samples):
        if value:
            start, quiet = at if start is None else start, 0
        elif start is not None and (quiet := quiet + 1) >= RATE // 2:
            found.append((start / RATE, (at - quiet + 1) / RATE))
            start = None
    if start is not None:
        found.append((start / RATE, (len(samples) - quiet) / RATE))
    return found


def stamp(seconds: float) -> str:
    return f"00:00:{int(seconds):02d},{round(seconds % 1 * 1000):03d}"


class Sarvam:
    """Content Studio as its documentation describes it."""

    def __init__(self):
        self.requests, self.created, self.uploads, self.started = [], [], {}, []
        self.cloning, self.status, self.upload_status, self.failed_language = False, "completed", 200, None
        self.stretch, self.upload_url = 0.0, None
        self.asked = {}

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.url.host == "upload.example":
            if self.upload_status == 200:
                self.uploads[path.strip("/")] = request.content
            return httpx.Response(self.upload_status)
        if request.url.host == "download.example":
            job, language, kind = path.strip("/").split("/")
            sound = plain_wav(self.uploads[job])
            if kind == "audio":
                sound = sound + array.array("h", [5000] * round(self.stretch * RATE))
                out = io.BytesIO()
                with wave.open(out, "wb") as written:
                    written.setnchannels(1)
                    written.setsampwidth(2)
                    written.setframerate(RATE)
                    written.writeframes(sound.tobytes())
                return httpx.Response(200, content=out.getvalue())
            cues = "".join(
                f"{n}\n{stamp(start)} --> {stamp(end)}\n{language} line {n}\n\n"
                for n, (start, end) in enumerate(spoken(plain_wav(self.uploads[job])), 1)
            )
            return httpx.Response(200, content=cues.encode("utf-8-sig"))
        route = path.removeprefix("/dubbing")
        if route == "/jobs":
            body = json.loads(request.content)
            self.created.append(body)
            job = f"dub_{len(self.created)}"
            answer = json.loads(json.dumps(SPEC["create_response"]))
            answer["data"] |= {"job_id": job, "upload_url": self.upload_url or f"https://upload.example/{job}?sig=x"}
            if self.cloning is None:
                del answer["data"]["voice_cloning"]
            else:
                answer["data"]["voice_cloning"] = self.cloning
            return httpx.Response(200, json=answer)
        job = route.split("/")[2]
        if route.endswith("/start"):
            self.started.append(job)
            return httpx.Response(200, json={"status": "success"})
        self.asked[(job, route.split("/")[3])] = count = self.asked.get((job, route.split("/")[3]), 0) + 1
        if route.endswith("/live-status"):
            status = "in_progress" if count == 1 else self.status
            if job not in self.started:
                status = "not_started"
            return httpx.Response(200, json={"status": "success", "data": {"job_id": job, "status": status}})
        limit = int(parse_qs(request.url.query.decode()).get("limit", [SPEC["export_status_default_limit"]])[0])
        languages = self.created[int(job.split("_")[1]) - 1]["target_langs"]
        entries = [
            {"id": f"{language}-{kind}", "target_language": language, "export_type": kind,
             "status": "in_progress" if count == 1 else "completed",
             **({"download_url": f"https://download.example/{job}/{language}/{kind}"} if count > 1 else {})}
            for language in languages if language != self.failed_language for kind in ("audio", "srt")
        ]
        return httpx.Response(200, json={"status": "success", "data": {"exports": entries[:limit]}})


@pytest.fixture
def sarvam(monkeypatch):
    server = Sarvam()
    client = httpx.AsyncClient
    monkeypatch.setattr(script.httpx, "AsyncClient",
                        lambda **options: client(transport=httpx.MockTransport(lambda r: server.respond(r)), **options))
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    turns = script.the_clip()[2]
    server.turns, server.clip = turns, fake_clip(turns)

    def decode(sound, suffix):
        return server.clip if suffix == ".m4a" else plain_wav(sound)

    monkeypatch.setattr(script, "decode", decode)
    monkeypatch.setattr(script, "encode", lambda samples, path: script.wav(samples, path))
    return server


def run(monkeypatch, tmp_path, *args: str, answer: str = "yes") -> int:
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    return script.main([*args, "--out", str(tmp_path), "--work", str(tmp_path / "work"), "--every", "0"])


def manifest(tmp_path) -> dict:
    return json.loads((tmp_path / "dubs.json").read_text(encoding="utf-8"))


def test_every_request_is_the_one_the_documentation_gives(sarvam, monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path) == 0
    for body in sarvam.created:
        assert set(body) <= set(SPEC["create_fields"])
        assert set(body["target_langs"]) <= set(SPEC["target_langs"]) and body["src_lang"] == "or-IN"
        assert set(body["export_options"]) <= set(SPEC["export_options"]) and body["pace_preset"] in SPEC["pace_presets"]
        assert (body["voice_cloning"], body["num_speakers"], body["editor_flow"]) == (False, 1, False)
    assert [body["voice_id"] for body in sarvam.created] == ["ishita", "ritu"]
    assert settings.SARVAM_DUBBING_URL == SPEC["url"]


def test_there_is_no_argument_that_could_ask_for_a_clone():
    for function in (dubbing.request_body, dubbing.create):
        assert not [name for name in inspect.signature(function).parameters if "clon" in name]
    assert dubbing.request_body("or-IN", ["hi-IN"], "ishita", "x")["voice_cloning"] is False
    for voice, targets in (("Ishita ", ["hi-IN"]), ("", ["hi-IN"]), ("ishita", []), ("ishita", ["or-IN"]),
                           ("ishita", ["fr-FR"])):
        with pytest.raises(dubbing.DubbingFailed):
            dubbing.request_body("or-IN", targets, voice, "x")


@pytest.mark.parametrize("cloning", [True, None])
def test_a_job_that_might_clone_stops_before_anything_is_uploaded(sarvam, monkeypatch, tmp_path, capsys, cloning):
    sarvam.cloning = cloning
    assert run(monkeypatch, tmp_path) == 1
    assert "will not clone a voice" in capsys.readouterr().out
    assert sarvam.uploads == {} and sarvam.started == [] and len(sarvam.created) == 1


def test_each_turn_comes_back_where_it_was(sarvam, monkeypatch, tmp_path, capsys):
    """Three languages are six files for each job, one more than the service lists unless asked."""
    assert run(monkeypatch, tmp_path, "--languages", "hi-IN", "en-IN", "ta-IN") == 0
    assert len(sarvam.created) == 2 and len(sarvam.uploads) == 2 and len(sarvam.started) == 2
    said = capsys.readouterr().out
    # The maintainer is told what else must change now that there is a dub: tests hold them to it.
    assert all(part in said for part in ("products.json", '"tried"', "README.md", "not yet tried live"))
    saved = manifest(tmp_path)
    assert list(saved["dubs"]) == ["hi-IN", "en-IN", "ta-IN"] and saved["turns"] == sarvam.turns
    for language, dub in saved["dubs"].items():
        track = plain_wav((tmp_path / dub["file"]).read_bytes())
        assert track == sarvam.clip, language  # the same voice levels, at the same times, pause and all
        assert dub["voices"] == {"asha": "ishita", "parent": "ritu"}
        assert [(line["asha"], line["start"], line["end"]) for line in dub["lines"]] == [
            (turn["asha"], turn["start"], turn["end"]) for turn in sarvam.turns
        ]
        assert all(line["text"].startswith(f"{language} line") for line in dub["lines"])
    assert script.rebuild_demo.dub_problems(saved, tmp_path) == []
    (tmp_path / saved["dubs"]["hi-IN"]["file"]).write_bytes(b"changed")
    assert "hi-IN" in script.rebuild_demo.dub_problems(saved, tmp_path)[0]


def test_each_speaker_goes_alone_with_silence_between_turns(sarvam, monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path) == 0
    asha, parent = (plain_wav(sarvam.uploads[job]) for job in ("dub_1", "dub_2"))
    assert len(spoken(asha)) == 2 and len(spoken(parent)) == 1
    heights = lambda sound: {abs(value) for value in sound} - {0, 10}
    assert heights(parent) == {4000} and heights(asha) == {3000, 5000}  # neither file has the other's voice


def test_a_language_the_job_could_not_dub_is_left_out(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.status, sarvam.failed_language = "partial_failure", "en-IN"
    assert run(monkeypatch, tmp_path) == 1
    assert list(manifest(tmp_path)["dubs"]) == ["hi-IN"]
    assert "en-IN: not dubbed for both speakers" in capsys.readouterr().out
    assert not (tmp_path / "basanti-1-moment.en-IN.m4a").exists()


def test_a_file_that_never_comes_costs_only_its_own_language(sarvam, monkeypatch, tmp_path, capsys):
    """The job said it was done and never lists one language: the others were paid for, and are kept."""
    sarvam.failed_language = "en-IN"
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(dubbing.time, "monotonic", lambda: next(clock))
    assert run(monkeypatch, tmp_path) == 1
    assert list(manifest(tmp_path)["dubs"]) == ["hi-IN"]
    assert "en-IN: not dubbed for both speakers" in capsys.readouterr().out


def test_a_partly_failed_job_is_not_given_up_before_its_files_are_listed(sarvam, monkeypatch, tmp_path):
    sarvam.status = "partial_failure"
    original = sarvam.respond

    def late(request):
        answer = original(request)
        if request.url.path.endswith("/export-status") and sarvam.asked[(request.url.path.split("/")[3], "export-status")] == 1:
            return httpx.Response(200, json={"status": "success", "data": {"exports": []}})
        return answer

    sarvam.respond = late
    assert run(monkeypatch, tmp_path) == 0 and list(manifest(tmp_path)["dubs"]) == ["hi-IN", "en-IN"]


def test_a_failed_job_saves_nothing(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.status = "failed"
    assert run(monkeypatch, tmp_path) == 1
    assert "Stopped: Job dub_1 failed" in capsys.readouterr().out and not (tmp_path / "dubs.json").exists()


def test_an_upload_address_that_has_expired_is_said_so(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.upload_status = 403
    assert run(monkeypatch, tmp_path) == 1
    assert "address has expired" in capsys.readouterr().out and sarvam.started == []


def test_the_key_goes_to_sarvam_and_to_no_address_it_hands_out(sarvam, monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path) == 0
    hosts = {request.url.host: SPEC["key_header"] in request.headers for request in sarvam.requests}
    assert hosts == {"api.sarvam.ai": True, "upload.example": False, "download.example": False}
    upload = next(r for r in sarvam.requests if r.url.host == "upload.example")
    assert upload.method == "PUT" and upload.headers["x-ms-blob-type"] == "BlockBlob"


def test_an_address_without_https_is_not_used(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.upload_url = "http://upload.example/dub_1?sig=x"
    assert run(monkeypatch, tmp_path) == 1
    assert "not safe to use" in capsys.readouterr().out and sarvam.uploads == {}


def test_a_dub_that_would_speak_over_the_next_turn_is_not_saved(sarvam, monkeypatch, tmp_path, capsys):
    sarvam.stretch = 2.5  # the last turn of each file runs on past where the clip ends
    assert run(monkeypatch, tmp_path) == 1
    assert "heard over the next one" in capsys.readouterr().out and not (tmp_path / "dubs.json").exists()


def test_only_the_demos_own_clip_is_ever_sent(sarvam, monkeypatch, tmp_path):
    sounds = tmp_path / "other"
    sounds.mkdir()
    (sounds / "basanti-1-moment.m4a").write_bytes(b"someone else's recording")
    monkeypatch.setattr(script.rebuild_demo, "SOUNDS", sounds)
    with pytest.raises(SystemExit, match="not the one the demo plays"):
        run(monkeypatch, tmp_path)
    assert sarvam.requests == []
    assert not [a for a in ("--file", "--input", "--clip") if a in inspect.getsource(script.main)]


def test_the_price_is_said_first_and_nothing_is_sent_without_yes(sarvam, monkeypatch, tmp_path, capsys):
    assert run(monkeypatch, tmp_path, answer="") == 0
    said = capsys.readouterr().out
    assert sarvam.requests == [] and "about ₹29" in said and "Nothing was sent." in said
    assert dubbing.rupees([16.2, 3.9], 1) == 14.0  # whole seconds, for each language


def test_two_speakers_need_two_voices(sarvam, monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="two voices"):
        run(monkeypatch, tmp_path, "--parent-voice", "ishita")
    assert sarvam.requests == []


def test_no_route_of_the_app_can_dub():
    """A family's recording cannot reach a dubbing job: only the maintainer's script imports it."""
    backend = REPO / "backend"
    for path in [backend / "main.py", *(backend / "app").rglob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text())):
            names = [alias.name for alias in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            module = getattr(node, "module", None) or ""
            assert not (module.endswith("dubbing") or any(name.endswith("dubbing") for name in names)), path


def test_subtitles_are_read_however_a_line_breaks():
    srt = "1\r\n00:00:01,500 --> 00:00:02,000\r\nOne\r\nline\r\n\r\n2\n00:00:03.25 --> 00:01:00.000\nTwo"
    assert script.subtitles(srt) == [(1.5, 2.0, "One line"), (3.25, 60.0, "Two")]


def test_the_safety_scan_knows_a_signed_upload_address():
    """Content Studio's upload and download addresses carry their own permission: none may be committed."""
    found = importlib.util.spec_from_file_location("public_safety_scan", REPO / "scripts" / "public_safety_scan.py")
    scan = importlib.util.module_from_spec(found)
    found.loader.exec_module(scan)
    signature = "Ab3%2F" * 8  # put together here, so this file does not itself hold one
    for name in ("sig", "X-Amz-Signature", "X-Goog-Signature"):
        line = f"https://store.example/dubbing/job.m4a?sv=2024&{name}={signature}"
        assert scan.scan_text("note.md", line, []) == ["note.md:1: signed address"], name
    assert scan.scan_text("note.md", "https://store.example/job.m4a?sig=x", []) == []


# --- a run that has been paid for is not lost -----------------------------------------------------


def stumble(sarvam, matches, status: int = 502, times: int = 1, after: bool = False) -> list:
    """The first requests that match are answered with a failure. `after`: it happened all the same."""
    real, hit = sarvam.respond, []

    def respond(request):
        if not (matches(request) and len(hit) < times):
            return real(request)
        hit.append(request)
        if after:
            real(request)
        else:
            sarvam.requests.append(request)
        return httpx.Response(status, json={"error": {"message": "a bad moment"}})

    sarvam.respond = respond
    return hit


def ends(*tails):
    return lambda request: request.url.path.endswith(tails)


def made_or_started(requests) -> list[str]:
    return [r.url.path for r in requests if r.method in ("POST", "PUT")]


def saved_dubs(tmp_path) -> list[str]:
    return list(manifest(tmp_path)["dubs"]) if (tmp_path / "dubs.json").exists() else []


@pytest.mark.parametrize("what", [
    ends("/live-status"),
    ends("/export-status"),
    lambda r: r.url.host == "download.example" and "/en-IN/" in r.url.path,
], ids=["a look at a job", "a look at its files", "a download"])
@pytest.mark.parametrize("status", [502, 429])
def test_one_stumble_after_paying_loses_nothing(sarvam, monkeypatch, tmp_path, what, status):
    assert stumble(sarvam, what, status) == []
    assert run(monkeypatch, tmp_path) == 0
    assert saved_dubs(tmp_path) == ["hi-IN", "en-IN"] and sarvam.started == ["dub_1", "dub_2"]


def test_a_start_whose_answer_is_lost_is_not_sent_again(sarvam, monkeypatch, tmp_path, capsys):
    hit = stumble(sarvam, ends("dub_2/start"), 500, after=True)
    assert run(monkeypatch, tmp_path) == 0
    assert len(hit) == 1 and sarvam.started == ["dub_1", "dub_2"] and saved_dubs(tmp_path) == ["hi-IN", "en-IN"]
    assert "was lost" in capsys.readouterr().out


@pytest.mark.parametrize("what", [ends("/jobs"), lambda r: r.url.host == "upload.example", ends("/start")],
                         ids=["create", "upload", "start"])
def test_a_request_that_makes_fills_or_starts_is_sent_once(sarvam, monkeypatch, tmp_path, what):
    hit = stumble(sarvam, what, 503, times=100)
    monkeypatch.setattr(script, "WITHIN", 0.2)
    assert run(monkeypatch, tmp_path) == 1
    assert len(hit) == 1


def test_a_refusal_is_not_asked_again(sarvam, monkeypatch, tmp_path):
    hit = stumble(sarvam, ends("/live-status"), 401, times=100)
    assert run(monkeypatch, tmp_path) == 1 and len(hit) == 1


def test_the_job_ids_are_said_and_written_before_the_first_start(sarvam, monkeypatch, tmp_path, capsys):
    real, seen = sarvam.respond, []

    def respond(request):
        if request.url.path.endswith("/start") and not seen:
            seen.append((capsys.readouterr().out, json.loads((tmp_path / "work/dub_1/jobs.json").read_text())))
        return real(request)

    sarvam.respond = respond
    assert run(monkeypatch, tmp_path) == 0
    said, state = seen[0]
    assert "dub_1" in said and "dub_2" in said
    assert state["jobs"] == {"asha": "dub_1", "parent": "dub_2"} and state["started"]
    assert "?" not in json.dumps(state)  # no signed address is kept


def test_a_stopped_run_is_finished_later_without_making_or_starting_anything(sarvam, monkeypatch, tmp_path, capsys):
    real = sarvam.respond
    stumble(sarvam, lambda r: r.url.host == "download.example", 500, times=10**9)
    monkeypatch.setattr(script, "WITHIN", 0.2)
    assert run(monkeypatch, tmp_path) == 1
    assert "--resume" in capsys.readouterr().out and saved_dubs(tmp_path) == []
    sarvam.respond = real  # the service is well again
    before = len(sarvam.requests)
    assert run(monkeypatch, tmp_path, "--resume", answer="") == 0  # nothing to say yes to
    assert made_or_started(sarvam.requests[before:]) == [] and len(sarvam.created) == 2
    assert saved_dubs(tmp_path) == ["hi-IN", "en-IN"]
    assert "A dub is in the demo now" in capsys.readouterr().out


def test_every_file_is_down_before_any_is_worked_on_and_makes_the_dub_again_free(sarvam, monkeypatch, tmp_path):
    """So a dub that cannot be put together here can be put together again, without a request."""
    real = script.put_back

    def not_yet(*args):
        raise script.Overlapping("not this time")

    monkeypatch.setattr(script, "put_back", not_yet)
    assert run(monkeypatch, tmp_path) == 1 and saved_dubs(tmp_path) == []
    kept = sorted(p.name for p in (tmp_path / "work/dub_1").iterdir() if p.name != "jobs.json")
    assert kept == sorted(f"{language}-{who}.{ext}" for language in ("hi-IN", "en-IN") for who in ("asha", "parent")
                          for ext in ("wav", "srt"))
    monkeypatch.setattr(script, "put_back", real)
    before = len(sarvam.requests)
    assert run(monkeypatch, tmp_path, "--resume") == 0
    assert sarvam.requests[before:] == [] and saved_dubs(tmp_path) == ["hi-IN", "en-IN"]
    with pytest.raises(SystemExit, match="no stopped run"):
        run(monkeypatch, tmp_path, "--resume")


def test_a_run_of_another_cut_of_the_clip_is_not_finished(sarvam, monkeypatch, tmp_path):
    stumble(sarvam, ends("/live-status"), 401)
    assert run(monkeypatch, tmp_path) == 1
    record = tmp_path / "work/dub_1/jobs.json"
    record.write_text(json.dumps(json.loads(record.read_text()) | {"clip_sha256": "an older cut"}))
    with pytest.raises(SystemExit, match="cut again"):
        run(monkeypatch, tmp_path, "--resume")


def test_resume_never_starts_a_job_that_never_started(sarvam, monkeypatch, tmp_path, capsys):
    stumble(sarvam, ends("dub_2/start"), 400)
    assert run(monkeypatch, tmp_path) == 1 and sarvam.started == ["dub_1"]
    capsys.readouterr()
    before = len(sarvam.requests)
    assert run(monkeypatch, tmp_path, "--resume") == 1
    assert made_or_started(sarvam.requests[before:]) == [] and sarvam.started == ["dub_1"]
    assert "was never started" in capsys.readouterr().out


def test_an_unfinished_run_is_mentioned_before_money_is_spent_again(sarvam, monkeypatch, tmp_path, capsys):
    stumble(sarvam, ends("/live-status"), 401)
    assert run(monkeypatch, tmp_path) == 1
    capsys.readouterr()
    assert run(monkeypatch, tmp_path, answer="") == 0
    said = capsys.readouterr().out
    assert said.index("--resume finishes it, free") < said.index("about ₹29")


# --- a line that runs long is heard whole, or not at all ------------------------------------------

FIRST_LINE_ENDS = 0.15 + 4.46  # where Asha's first line stops in her own file, in seconds


def lengthen(monkeypatch, sarvam, longer: float) -> None:
    """Asha's first dubbed line runs on for this much longer than what was sent."""
    real = script.decode

    def decode(sound, suffix):
        samples = real(sound, suffix)
        if suffix == ".wav" and len(samples) > 12 * RATE:
            samples = array.array("h", samples)
            for at in range(round(FIRST_LINE_ENDS * RATE), round((FIRST_LINE_ENDS + longer) * RATE)):
                samples[at] = 7000
        return samples

    monkeypatch.setattr(script, "decode", decode)


def stretches(samples: array.array, value: int) -> list[tuple[float, float]]:
    found: list[list[int]] = []
    for at, sample in enumerate(samples):
        if sample == value:
            if found and at == found[-1][1]:
                found[-1][1] = at + 1
            else:
                found.append([at, at + 1])
    return [(round(a / RATE, 2), round(b / RATE, 2)) for a, b in found]


@pytest.mark.parametrize("longer", [0.3, 0.6, 1.0])
def test_a_long_first_line_is_heard_whole_before_the_answer(sarvam, monkeypatch, tmp_path, longer):
    lengthen(monkeypatch, sarvam, longer)
    assert run(monkeypatch, tmp_path, "--languages", "hi-IN") == 0
    track = plain_wav((tmp_path / manifest(tmp_path)["dubs"]["hi-IN"]["file"]).read_bytes())
    assert stretches(track, 7000) == [(4.66, round(4.66 + longer, 2))]  # in one piece, and nowhere else


@pytest.mark.parametrize("longer, why", [(1.6, "heard over the next one"), (2.3, "no silence between")])
def test_a_line_too_long_to_fit_costs_the_language_and_keeps_the_files(sarvam, monkeypatch, tmp_path, capsys,
                                                                       longer, why):
    lengthen(monkeypatch, sarvam, longer)
    assert run(monkeypatch, tmp_path, "--languages", "hi-IN") == 1
    said = capsys.readouterr().out
    assert why in said and "Sarvam's files are in" in said and saved_dubs(tmp_path) == []
    assert (tmp_path / "work/dub_1/hi-IN-asha.wav").is_file()


def two_lines(*speech: tuple[float, float]):
    """A dubbed file of two lines, the second sent to begin at 6.76 s, with sound where it says."""
    samples = array.array("h", bytes(2 * round(17 * RATE)))
    for start, end in speech:
        for at in range(round(start * RATE), round(end * RATE)):
            samples[at] = 5000
    places = [script.Place(0, round(4.76 * RATE), 0, {}), script.Place(round(6.76 * RATE), len(samples), 0, {})]
    return samples, places


def cut_at(samples, places, cues=()) -> float:
    return script.cuts(samples, places, list(cues))[1][0] / RATE


def test_the_cut_is_in_the_silence_that_ends_where_the_second_line_begins():
    assert 4.6 < cut_at(*two_lines((0.2, 4.6), (6.9, 16))) < 6.9
    # A pause inside the first line, or early in the second, is not the space between them.
    assert 5.9 < cut_at(*two_lines((0.2, 2.0), (3.0, 5.9), (6.9, 16))) < 6.9
    assert 5.9 < cut_at(*two_lines((0.2, 5.9), (6.9, 7.5), (8.2, 16))) < 6.9
    # The second line pushed later by the dub is followed.
    assert 6.9 < cut_at(*two_lines((0.2, 6.9), (7.9, 16))) < 7.9


def test_a_pause_inside_a_line_that_runs_into_the_next_is_not_cut_at():
    with pytest.raises(script.Overlapping, match="no silence"):
        cut_at(*two_lines((0.2, 4.0), (4.6, 6.66), (6.9, 16)))


def test_a_subtitle_across_the_cut_means_the_lines_cannot_be_told_apart():
    with pytest.raises(script.Overlapping, match="subtitle"):
        cut_at(*two_lines((0.2, 4.6), (6.9, 16)), cues=[(4.0, 7.5, "one line, by its times")])
