"""Sarvam Content Studio dubbing, for the demo's own clip and nothing else.

Built to https://docs.sarvam.ai/creative/api/dubbing (job lifecycle and create reference). Not yet
tried with a key: `scripts/dub_demo.py` is how the maintainer does that.

No route of the app imports this, so a family's recording cannot reach it. A job is one speaker in
one of Sarvam's ready-made voices. **There is no argument for cloning a voice**: every request says
no, and an answer that says a job will clone is where the job stops, before anything is uploaded.

A request that makes, fills or starts a job is sent once. A request that only reads (where a job has
got to, what files it has, a file) is tried again when the network or the service stumbles, because
by then the job has been paid for. No request, audio or answer is logged.
"""

import asyncio
import math
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from config import settings

# What the app can be read in, but for Odia, which is the language of the clip itself.
TARGETS = ("en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "pa-IN", "ta-IN", "te-IN")
RUPEES_A_MINUTE = 40  # for each language, pay as you go, before tax: read on 27 December 2026
EXPORTS = ("audio", "srt")
EXPORT_LIMIT = 100  # the answer holds five unless more are asked for
FINAL = ("completed", "partial_failure", "failed", "deleted")
MAX_DOWNLOAD_BYTES = 30_000_000
TIMEOUT_SECONDS = 60


class DubbingFailed(RuntimeError):
    """What to tell the maintainer who ran the script."""


class Transient(DubbingFailed):
    """A failure that the next try may not meet: the network, or the service having a bad moment."""


def _passing(status: int) -> bool:
    return status == 429 or status >= 500


class _Created(BaseModel):
    job_id: str
    upload_url: str
    voice_cloning: bool


class _Status(BaseModel):
    status: str
    error_message: str | None = None


class _Export(BaseModel):
    export_type: str
    target_language: str
    status: str
    download_url: str | None = None


class _Exports(BaseModel):
    exports: list[_Export]


@dataclass(frozen=True)
class Job:
    id: str
    upload_url: str


def rupees(seconds: list[float], languages: int) -> float:
    """What jobs on sound of these lengths cost. Sarvam counts whole seconds for each language."""
    return sum(math.ceil(length) for length in seconds) * languages * RUPEES_A_MINUTE / 60


def request_body(source: str, targets: list[str], voice: str, name: str) -> dict:
    """The exact job asked for. Nothing in it can be set to clone a voice."""
    if not re.fullmatch(r"[a-z]+", voice):
        raise DubbingFailed(f"{voice!r} is not the name of a voice.")
    if not targets or set(targets) - set(TARGETS) or source in targets:
        raise DubbingFailed(f"The languages to dub into are among: {', '.join(TARGETS)}.")
    return {
        "src_lang": source,
        "target_langs": targets,
        "export_options": list(EXPORTS),
        "voice_cloning": False,
        "voice_id": voice,
        "pace_preset": "normal",
        "num_speakers": 1,  # more than one speaker is always cloned
        "editor_flow": False,  # which costs twice as much
        "job_name": name,
    }


async def _ask(client: httpx.AsyncClient, method: str, path: str, **options) -> dict:
    """One request with the key, and the `data` of its answer."""
    try:
        response = await client.request(
            method,
            f"{settings.SARVAM_DUBBING_URL}{path}",
            headers={"api-subscription-key": settings.SARVAM_API_KEY or ""},
            **options,
        )
    except httpx.HTTPError as e:
        raise Transient(f"Sarvam could not be reached ({type(e).__name__}).") from e
    try:
        answer = response.json()
    except ValueError:
        answer = {}
    if response.status_code >= 300 or not isinstance(answer, dict):
        error = answer.get("error") if isinstance(answer, dict) else None
        said = (error or {}).get("message") if isinstance(error, dict) else None
        said = said or (answer.get("message") if isinstance(answer, dict) else None)
        failure = Transient if _passing(response.status_code) else DubbingFailed
        raise failure(f"Sarvam returned {response.status_code}: {str(said or '')[:200]}")
    return answer.get("data") if isinstance(answer.get("data"), dict) else {}


def _read(model: type[BaseModel], data: dict):
    try:
        return model.model_validate(data)
    except ValidationError as e:
        raise DubbingFailed(f"Sarvam's answer was not in the shape its documentation gives ({model.__name__}).") from e


async def create(client: httpx.AsyncClient, source: str, targets: list[str], voice: str, name: str) -> Job:
    """Make a job. Nothing is billed until it is started."""
    data = await _ask(client, "POST", "/jobs", json=request_body(source, targets, voice, name))
    # An answer that does not say it will not clone is taken to say that it will.
    if data.get("voice_cloning") is not False:
        raise DubbingFailed("Sarvam did not say that this job will not clone a voice. Nothing was uploaded.")
    made = _read(_Created, data)
    return Job(made.job_id, made.upload_url)


def _signed(url: str) -> str:
    """An address Sarvam gave us for one file. It is called without our key, over HTTPS, unless the
    service itself is a local stand-in."""
    service = urlsplit(settings.SARVAM_DUBBING_URL)
    given = urlsplit(url)
    if given.scheme == "https" or (given.scheme, given.netloc) == (service.scheme, service.netloc):
        return url
    raise DubbingFailed("Sarvam gave an address that is not safe to use.")


async def upload(client: httpx.AsyncClient, job: Job, audio: bytes) -> None:
    try:
        response = await client.put(
            _signed(job.upload_url),
            content=audio,
            headers={"Content-Type": "audio/wav", "x-ms-blob-type": "BlockBlob"},
        )
    except httpx.HTTPError as e:
        raise DubbingFailed(f"The sound could not be uploaded ({type(e).__name__}).") from e
    if response.status_code == 403:
        raise DubbingFailed("The upload address has expired. Run the script again: it makes a new job.")
    if response.status_code >= 300:
        raise DubbingFailed(f"The upload was refused with {response.status_code}.")


async def start(client: httpx.AsyncClient, job: Job) -> None:
    await _ask(client, "POST", f"/jobs/{job.id}/start")


async def _look(read, every: float, deadline: float):
    """Try a request that only reads until it answers or the time is up. Never one that spends."""
    while True:
        try:
            return await read()
        except Transient:  # a look is tried again
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(every)


async def status(client: httpx.AsyncClient, job: Job, every: float, within: float) -> _Status:
    """Where a job has got to."""

    async def read() -> _Status:
        return _read(_Status, await _ask(client, "GET", f"/jobs/{job.id}/live-status"))

    return await _look(read, every, time.monotonic() + within)


async def finished(client: httpx.AsyncClient, job: Job, languages: list[str], every: float, within: float) -> dict:
    """Wait for a job and its files, and give each file's address by (language, kind).

    A job can fail for some languages and not others. What failed is left out. A file still not made
    when the time is up is left out too: the others were paid for, and are kept.
    """
    deadline = time.monotonic() + within
    while True:
        now = await status(client, job, every, deadline - time.monotonic())
        if now.status in FINAL:
            break
        if time.monotonic() > deadline:
            raise DubbingFailed(f"Job {job.id} was not finished in time.")
        await asyncio.sleep(every)
    if now.status in ("failed", "deleted"):
        raise DubbingFailed(f"Job {job.id} {now.status}: {(now.error_message or '')[:200]}")

    async def exports() -> _Exports:
        answer = await _ask(client, "GET", f"/jobs/{job.id}/export-status", params={"limit": EXPORT_LIMIT})
        return _read(_Exports, answer)

    wanted = {(language, kind) for language in languages for kind in EXPORTS}
    while True:  # the files are made after the job is done
        listed = {(e.target_language, e.export_type): e for e in (await _look(exports, every, deadline)).exports}
        settled = {key for key, export in listed.items() if export.status in ("completed", "failed")}
        # A language that the job could not dub may never be listed.
        partial = now.status == "partial_failure" and listed and set(listed) <= settled
        if wanted <= settled or partial or time.monotonic() > deadline:
            break
        await asyncio.sleep(every)
    return {
        key: listed[key].download_url
        for key in wanted
        if key in listed and listed[key].status == "completed" and listed[key].download_url
    }


async def fetch(client: httpx.AsyncClient, url: str, every: float, within: float) -> bytes:
    address = _signed(url)

    async def read() -> bytes:
        try:
            response = await client.get(address, follow_redirects=True)
        except httpx.HTTPError as e:
            raise Transient(f"A file could not be downloaded ({type(e).__name__}).") from e
        if response.status_code >= 300 or len(response.content) > MAX_DOWNLOAD_BYTES:
            failure = Transient if _passing(response.status_code) else DubbingFailed
            raise failure(f"A file could not be downloaded ({response.status_code}).")
        return response.content

    return await _look(read, every, time.monotonic() + within)
