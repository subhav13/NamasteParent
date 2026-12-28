"""Sarvam Voice Agents: rehearsing calls against simulated parents, and one short talk in the browser.

Built to Sarvam's published OpenAPI file (https://docs.sarvam.ai/openapi/voice-agents.json) and to
what its browser SDK, `@sarvam/voice-agents-sdk`, asks for. Not yet tried with a key.

`ROUTES` is every request this code can make. None of them can ring anyone: Sarvam's telephony is
elsewhere in that API, and nothing here can be handed an address. A request that spends is sent once.
"""

import asyncio
import re
import time
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from app.utils.looks import Transient, look, passing
from config import settings

TIMEOUT_SECONDS = 30
RUPEES_A_TEST_CALL = 2  # Sarvam's price for one simulated call
FINAL = ("completed", "failed")

_SUITES = "/v1/{org}/{workspace}/test-suites"
_SUITE = _SUITES + "/{suite}"
# (method, which service, path)
ROUTES = {
    "create_suite": ("POST", "evals", _SUITES),
    "suite": ("GET", "evals", _SUITE),
    "map_variables": ("POST", "evals", _SUITE + "/mappings"),
    "run_suite": ("POST", "evals", _SUITE + "/runs"),
    "run_case": ("POST", "evals", _SUITE + "/test-cases/{case}/runs"),
    "runs": ("GET", "evals", _SUITE + "/runs"),
    "run": ("GET", "evals", _SUITE + "/runs/{run}"),
    "results": ("GET", "evals", _SUITE + "/runs/{run}/test-cases/{case}"),
    "session": ("GET", "runtime", "/orgs/{org}/workspaces/{workspace}/apps/{app}/url"),
}
# An ID goes into a path: it may hold nothing that would make it another path.
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}(\.[A-Za-z0-9_-]+)*")


class VoiceAgentsFailed(RuntimeError):
    """What to tell the maintainer. It holds no key, ID or address."""


class Refused(VoiceAgentsFailed):
    """Sarvam did not take the request: whatever it would have spent was not spent. Any other
    failure of a request that spends leaves it unknown whether it did."""


class _Passing(VoiceAgentsFailed, Transient):
    """A bad moment: `look` tries it again."""


class _Busy(Refused, Transient):
    """Not taken, and worth trying again: it was never sent, or Sarvam said to wait."""


class _Suite(BaseModel):
    test_suite_id: str


class _Case(BaseModel):
    test_case_id: str
    name: str


class _SuiteDetail(BaseModel):
    test_cases: list[_Case]


class _Accepted(BaseModel):
    run_id: str


class CaseCount(BaseModel):
    """Sarvam's own count of one test case's executions, and of those that passed."""

    test_case_id: str
    total_executions: int
    passed: int


class Run(BaseModel):
    run_id: str
    run_name: str | None = None
    status: str
    total_executions: int = 0
    completed_executions: int = 0
    test_cases: list[CaseCount] | None = None


class _Runs(BaseModel):
    items: list[Run]


class Turn(BaseModel):
    role: str
    content: str


class Mark(BaseModel):
    name: str
    verdict: str
    reasoning: str = ""


class Execution(BaseModel):
    transcript: list[Turn] | None = None
    evaluation_results: list[Mark] | None = None


class _Results(BaseModel):
    executions: list[Execution]


class Session(BaseModel):
    url: str
    reference_id: str


def can_test() -> bool:
    return all((settings.SARVAM_AGENTS_API_KEY, settings.SARVAM_ORG_ID, settings.SARVAM_WORKSPACE_ID,
                settings.SARVAM_AGENT_APP_ID, settings.SARVAM_AGENT_APP_VERSION))


def _base(service: str) -> str:
    return (settings.SARVAM_EVALS_URL if service == "evals" else settings.SARVAM_APP_RUNTIME_URL).rstrip("/")


def address(route: str, **ids: str) -> tuple[str, str]:
    """The method and address of one of `ROUTES`, the only requests there are."""
    method, service, path = ROUTES[route]
    named = {"org": settings.SARVAM_ORG_ID, "workspace": settings.SARVAM_WORKSPACE_ID,
             "app": settings.SARVAM_AGENT_APP_ID, **ids}
    for part in re.findall(r"{(\w+)}", path):
        if not _ID.fullmatch(named.get(part) or ""):
            raise Refused(f"That is not an ID Sarvam could have given ({part}).")
    return method, _base(service) + path.format(**named)


async def _ask(client: httpx.AsyncClient, route: str, model: type[BaseModel] | None, *, body: dict | None = None,
               query: dict | None = None, **ids: str):
    method, url = address(route, **ids)
    try:
        response = await client.request(method, url, json=body, params=query,
                                        headers={"X-API-Key": settings.SARVAM_AGENTS_API_KEY or ""})
    except httpx.HTTPError as e:
        # Without a connection nothing was sent. After one, the answer may only be lost.
        failure = _Busy if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) else _Passing
        raise failure(f"Sarvam could not be reached ({type(e).__name__}).") from e
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if response.status_code >= 300:
        said = {401: "it did not accept SARVAM_AGENTS_API_KEY", 403: "it did not accept SARVAM_AGENTS_API_KEY",
                402: "the workspace has no credits left", 404: "it has nothing at these IDs",
                422: "it did not understand the request"}.get(response.status_code, "")
        refused, again = 400 <= response.status_code < 500, passing(response.status_code)
        failure = (_Busy if again else Refused) if refused else (_Passing if again else VoiceAgentsFailed)
        raise failure(f"Sarvam returned {response.status_code}{': ' + said if said else ''}.")
    if model is None:
        return None
    try:
        return model.model_validate(answer)
    except ValidationError as e:
        raise VoiceAgentsFailed(f"Sarvam's answer was not in the shape its documentation gives ({route}).") from e


async def create_suite(client: httpx.AsyncClient, suite: dict) -> str:
    """Free: only running it is billed."""
    return (await _ask(client, "create_suite", _Suite, body=suite)).test_suite_id


async def case_ids(client: httpx.AsyncClient, suite_id: str, every: float, within: float) -> dict[str, str]:
    """Each test case's ID, by its name."""
    detail = await look(lambda: _ask(client, "suite", _SuiteDetail, suite=suite_id), every, time.monotonic() + within)
    return {case.name: case.test_case_id for case in detail.test_cases}


async def map_variables(client: httpx.AsyncClient, suite_id: str, names: list[str]) -> None:
    """Each of the agent's input variables takes the suite's variable of the same name."""
    body = {
        "app_id": settings.SARVAM_AGENT_APP_ID,
        "app_version": settings.SARVAM_AGENT_APP_VERSION,
        "variable_mapping": {name: name for name in names},
    }
    await _ask(client, "map_variables", None, body=body, suite=suite_id)


def run_body(name: str) -> dict:
    return {
        "app_id": settings.SARVAM_AGENT_APP_ID,
        "app_version": settings.SARVAM_AGENT_APP_VERSION,
        "frequency": 1,
        "run_name": name,
        "on_end_eval": True,
    }


async def start_run(client: httpx.AsyncClient, suite_id: str, name: str, case_id: str | None = None) -> str:
    """Spends: one case, or all of them. Sent once."""
    route, ids = ("run_case", {"case": case_id}) if case_id else ("run_suite", {})
    return (await _ask(client, route, _Accepted, body=run_body(name), suite=suite_id, **ids)).run_id


async def find_run(client: httpx.AsyncClient, suite_id: str, name: str, every: float, within: float) -> Run | None:
    """The run of this name, if Sarvam has one: how a lost answer to a start is looked into."""
    listed = await look(
        lambda: _ask(client, "runs", _Runs, query={"limit": 100}, suite=suite_id), every, time.monotonic() + within
    )
    return next((run for run in listed.items if run.run_name == name), None)


async def finished(client: httpx.AsyncClient, suite_id: str, run_id: str, every: float, within: float) -> Run:
    """Wait for a run to end."""
    deadline = time.monotonic() + within
    while True:
        run = await look(lambda: _ask(client, "run", Run, suite=suite_id, run=run_id), every, deadline)
        if run.status in FINAL:
            return run
        if time.monotonic() > deadline:
            raise VoiceAgentsFailed(
                f"The run was still at {run.completed_executions} of {run.total_executions} calls when time ran out."
            )
        await asyncio.sleep(every)


async def results(client: httpx.AsyncClient, suite_id: str, run_id: str, case_id: str, every: float,
                  within: float) -> list[Execution]:
    """The transcript and the judge's marks of one test case."""
    answered = await look(
        lambda: _ask(client, "results", _Results, suite=suite_id, run=run_id, case=case_id),
        every, time.monotonic() + within,
    )
    return answered.executions


async def session(client: httpx.AsyncClient) -> Session:
    """A single-use address for one talk with the agent from a browser. The key stays here."""
    query = {"interaction_type": "call", "version": settings.SARVAM_AGENT_APP_VERSION}
    given = await _ask(client, "session", Session, query=query)
    ours, theirs = urlsplit(_base("runtime")), urlsplit(given.url)
    local = ours.scheme == "http" and (theirs.scheme, theirs.netloc) == ("ws", ours.netloc)  # a stand-in
    if theirs.scheme != "wss" and not local:
        raise VoiceAgentsFailed("Sarvam gave an address that is not safe to use.")
    return given
