"""Drive legs against a launched instance: the dashboard in a browser, the rest over HTTP."""

import array
import base64
import io
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
import jwt
from PIL import ExifTags, Image
from pypdf import PdfWriter

import browsers
from isolation import EMAIL, JWT_SECRET, PASSWORD, USER_ID, WEBHOOK_SECRET
from proof import leg, now

_REPOSITORY = Path(__file__).resolve().parents[4]
SECRET = {"x-webhook-secret": WEBHOOK_SECRET}
ZONES = [
    "Asia/Kolkata", "Asia/Dubai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland",
    "Pacific/Honolulu", "America/Los_Angeles", "America/New_York", "America/Sao_Paulo",
    "Europe/London", "Europe/Berlin",
]
BACKEND_LIVE = ["FastAPI routes", "sign-in", "database layer and schema", "call rules",
                "scheduler tick and timers"]
BACKEND_MOCKED = ["Piopiy dialler", "voice agent connection"]
D1_MOCKED = "Cloudflare D1 (a local server that imitates its REST API)"
UI_LIVE = ["exported dashboard in Chrome", *BACKEND_LIVE]
UI_MOCKED = ["Cloudflare Pages routing (a local static server)", *BACKEND_MOCKED]
SHORT_RETRY = "12 minute retry delay shortened to 1 second"


def zone_near(hour: int) -> str:
    """A real time zone where it is about `hour` now, so the calling-hours rule stays on."""
    def distance(name):
        local = datetime.now(ZoneInfo(name))
        gap = abs(local.hour + local.minute / 60 - hour)
        return min(gap, 24 - gap)

    return min(ZONES, key=distance)


def zone_at(hour: int) -> str:
    """A time zone in which it is that hour now, so that a leg's clock is the same at any time."""
    offset = (hour - datetime.now(timezone.utc).hour + 11) % 24 - 11
    return f"Etc/GMT{-offset:+d}" if offset else "Etc/GMT"  # the sign is reversed in these names


def ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


class Api:
    """HTTP to one launched backend. Every request of a leg is recorded with its latency."""

    def __init__(self, base: str, transcript: Path, db: str = "sqlite"):
        self.client = httpx.Client(base_url=base, timeout=30)
        self.transcript = transcript
        self.db = db
        self.base = base
        self.record = None

    def leg(self, run: Path, name: str, feature: str, live: list[str], mocked: list[str]):
        """Legs run against D1 are recorded apart, as `<leg>@d1`."""
        if self.db == "d1":
            name, mocked = f"{name}@d1", [*mocked, D1_MOCKED]
        return leg(run, name, feature, live, mocked)

    def call(self, method: str, path: str, **kwargs) -> httpx.Response:
        start = time.monotonic()
        response = self.client.request(method, path, **kwargs)
        entry = {"method": method, "path": path, "status": response.status_code,
                 "latency_ms": round((time.monotonic() - start) * 1000, 1)}
        if not path.startswith("/__verify__"):
            if self.record:
                self.record.data["http"].append(entry)
            with self.transcript.open("a") as out:
                body = "(holds a token)" if "access_token" in response.text else response.text[:600]
                out.write(json.dumps({"ts": now(), "db": self.db, **entry, "response": body}) + "\n")
        return response

    def state(self) -> dict:
        return self.call("GET", "/__verify__/state").json()

    def rows(self, table: str) -> list[dict]:
        return self.state()["tables"].get(table, [])

    def dials(self) -> int:
        return len(self.state()["dials"])

    def seed(self, table: str, **row) -> dict:
        return self.control(f"seed/{table}", row)

    def control(self, name: str, body: dict | None = None) -> dict:
        response = self.call("POST", f"/__verify__/{name}", json=body or {})
        response.raise_for_status()
        return response.json()

    def patch(self, table: str, row_id: str, **changes) -> None:
        self.call("PATCH", f"/__verify__/row/{table}/{row_id}", json=changes).raise_for_status()

    def tick(self, times: int = 1) -> None:
        self.control("tick", {"times": times})

    def restore(self) -> dict:
        return self.control("restore")

    def register(self, email: str, password: str = PASSWORD) -> httpx.Response:
        return self.call("POST", "/api/auth/register", json={"email": email, "password": password})

    def login(self, email: str = EMAIL, password: str = PASSWORD) -> httpx.Response:
        return self.call("POST", "/api/auth/login", json={"email": email, "password": password})

    def signed_in(self, email: str = EMAIL) -> dict:
        return bearer(self.login(email).json()["access_token"])

    def snapshot(self) -> dict:
        state = self.state()
        keep = ("id", "name", "status", "attempt_count", "is_ad_hoc", "failure_reason",
                "daily_call_time", "ad_hoc_calls_remaining", "next_call_at", "next_retry_at")
        return {
            "dials": len(state["dials"]),
            **{table: [{k: row[k] for k in keep if k in row} for row in rows]
               for table, rows in state["tables"].items() if table in ("parents", "call_logs")},
        }

    def parent(self, hour: int = 13, **values) -> dict:
        row = {"user_id": USER_ID, "name": "Asha", "child_name": "Ravi",
               "phone_number": "+919999900001", "daily_call_time": "09:00",
               "timezone": zone_near(hour), **values}
        return self.seed("parents", **row)

    def webhook(self, log: dict, status: str, headers: dict | None = SECRET) -> httpx.Response:
        body = {"status": status, "log_id": log["id"], "parent_id": log["parent_id"]}
        return self.call("POST", "/api/calls/status-callback", json=body, headers=headers or {})

    def wait_for_dials(self, count: int, seconds: float = 6) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.dials() >= count:
                return True
            time.sleep(0.2)
        return False

    def wait_until_up(self, seconds: float = 30) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                return self.client.get("/__verify__/state", timeout=5).status_code == 200
            except httpx.HTTPError:
                time.sleep(0.2)
        return False


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def new_parent(name: str, phone: str) -> dict:
    """The body the Add parent form sends."""
    return {"name": name, "child_name": "Ravi", "phone_number": phone, "daily_call_time": "09:00",
            "call_frequency": "daily", "timezone": zone_near(13), "consent_confirmed": True}


def _start(api: Api, record) -> None:
    api.record = None
    api.restore()
    api.record = record


# --- scheduler, retries and guardrails ---------------------------------------


def no_duplicate_calls(run, api):
    with api.leg(run, "api-no-duplicate-scheduled-calls", "local-scheduler-and-retries",
             BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        api.parent(next_call_at=ago(seconds=5))
        record.data["db_before"] = api.snapshot()
        api.tick(times=5)
        record.equal("five overlapping sweeps dial once", api.dials(), 1)
        api.tick()
        record.equal("the next sweep does not dial again", api.dials(), 1)
        record.equal("one call record", len(api.rows("call_logs")), 1)
        record.data["db_after"] = api.snapshot()


def webhook_signature(run, api):
    with api.leg(run, "api-webhook-signature", "local-scheduler-and-retries",
             ["webhook secret check", *BACKEND_LIVE], BACKEND_MOCKED) as record:
        _start(api, record)
        parent = api.parent()
        log = api.seed("call_logs", parent_id=parent["id"])
        record.data["db_before"] = api.snapshot()
        for label, headers in (("missing", None), ("wrong", {"x-webhook-secret": "not-the-secret"})):
            status = api.webhook(log, "no-answer", headers).status_code
            record.equal(f"{label} secret is refused", status, 403)
            record.equal(f"{label} secret changes nothing", api.rows("call_logs")[0]["status"], "pending")
            record.data["webhook"][f"{label}_secret_status"] = status
        response = api.webhook(log, "no-answer")
        after = api.rows("call_logs")[0]
        record.equal("right secret is accepted", response.status_code, 200)
        record.equal("call marked unanswered", (after["status"], after["failure_reason"]),
                     ("failed", "not_answered"))
        record.data["webhook"]["right_secret_status"] = response.status_code
        record.data["db_after"] = api.snapshot()


def no_answer_retry_cap(run, api):
    with api.leg(run, "api-no-answer-retry-cap", "local-scheduler-and-retries",
             BACKEND_LIVE, [*BACKEND_MOCKED, SHORT_RETRY]) as record:
        _start(api, record)
        parent = api.parent(next_call_at=ago(seconds=5))
        record.data["db_before"] = api.snapshot()
        api.tick()
        statuses = []
        for attempt in range(1, 8):
            if not api.wait_for_dials(attempt):
                break
            statuses.append(api.webhook(api.rows("call_logs")[-1], "no-answer").status_code)
        time.sleep(2.5)
        logs = api.rows("call_logs")
        record.equal("five attempts and no more", (len(logs), api.dials()), (5, 5))
        record.equal("attempt numbers", [log["attempt_count"] for log in logs], [1, 2, 3, 4, 5])
        record.equal("nothing left waiting", logs[-1].get("next_retry_at"), None)
        next_call = api.rows("parents")[0].get("next_call_at") or ""
        record.check("schedule moved to a later day", next_call > ago(seconds=-3600), next_call)
        record.data["webhook"]["no_answer_statuses"] = statuses
        record.data["db_after"] = api.snapshot()
        record.data["parent_timezone"] = parent["timezone"]


def dropped_call_limit(run, api):
    with api.leg(run, "api-dropped-call-rung-once-more", "local-scheduler-and-retries",
             BACKEND_LIVE, [*BACKEND_MOCKED, SHORT_RETRY, "answering is set on the record"]
             ) as record:
        _start(api, record)
        api.parent(next_call_at=ago(seconds=5))
        record.data["db_before"] = api.snapshot()
        api.tick()
        for attempt in (1, 2):
            if not api.wait_for_dials(attempt):
                break
            log = api.rows("call_logs")[-1]
            api.patch("call_logs", log["id"], status="in-progress")  # the parent answered
            api.webhook(log, "failed")
        time.sleep(2.5)
        logs = api.rows("call_logs")
        record.equal("answered then broken: one more ring only", (len(logs), api.dials()), (2, 2))
        record.equal("recorded as dropped", [log["failure_reason"] for log in logs], ["call_dropped"] * 2)
        record.data["db_after"] = api.snapshot()


def manual_call_outside_hours(run, api):
    with api.leg(run, "api-manual-call-outside-hours", "add-family-and-schedule",
                 BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        headers = api.signed_in()
        parent = api.parent(hour=3)
        record.data["db_before"] = api.snapshot()
        response = api.call("POST", f"/api/calls/trigger/{parent['id']}",
                            headers=headers, json={"is_ad_hoc": True})
        record.equal("refused", response.status_code, 400)
        record.check("says the parent's local time", "right now" in response.text, response.text[:200])
        record.equal("nothing dialled", api.dials(), 0)
        record.equal("allowance untouched", api.rows("parents")[0]["ad_hoc_calls_remaining"], 5)
        record.data["db_after"] = api.snapshot()


def one_winner(run, api):
    with api.leg(run, "api-one-winner", "database-backends",
                 BACKEND_LIVE, [*BACKEND_MOCKED, SHORT_RETRY]) as record:
        _start(api, record)
        api.parent(next_call_at=ago(seconds=5))
        api.tick()
        log = api.rows("call_logs")[0]
        record.data["db_before"] = api.snapshot()
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(lambda _: api.webhook(log, "no-answer"), range(8)))
        statuses = [answer.status_code for answer in answers]
        outcomes = sorted(answer.json().get("reason", answer.json()["status"]) for answer in answers)
        api.wait_for_dials(2)
        time.sleep(2.5)
        record.equal("every delivery is accepted", statuses, [200] * 8)
        record.equal("one delivery closes the call, the rest find it closed",
                     outcomes, ["already_finalized"] * 7 + ["ok"])
        record.equal("one retry, not eight", (len(api.rows("call_logs")), api.dials()), (2, 2))
        record.data["webhook"]["concurrent_statuses"] = statuses
        record.data["db_after"] = api.snapshot()


def restart_keeps_retry(run, api):
    with api.leg(run, "api-restart-keeps-retry", "database-backends", BACKEND_LIVE,
                 [*BACKEND_MOCKED, "12 minute retry delay shortened to 8 seconds"]) as record:
        _start(api, record)
        headers = api.signed_in()
        api.control("retry-delay", {"seconds": 8})
        api.parent(next_call_at=ago(seconds=5))
        api.tick()
        api.webhook(api.rows("call_logs")[0], "no-answer")
        before = api.state()
        record.equal("a retry is waiting in memory",
                     sum(name.startswith("retry-") for name in before["timers"]), 1)
        record.check("and stored on its call", bool(before["tables"]["call_logs"][0]["next_retry_at"]))
        record.data["db_before"] = api.snapshot()
        api.control("restart")
        time.sleep(1)
        record.check("the server comes back", api.wait_until_up())
        after = api.state()
        record.equal("memory is empty after the restart", (after["timers"], len(after["dials"])), ([], 0))
        record.equal("the earlier sign-in still works",
                     api.call("GET", "/api/auth/me", headers=headers).status_code, 200)
        api.tick()
        record.check("the retry is dialled", api.wait_for_dials(1, 15))
        time.sleep(2)
        record.equal("once", (len(api.rows("call_logs")), api.dials()), (2, 1))
        record.data["db_after"] = api.snapshot()


def database_outage(run, api):
    with api.leg(run, "api-database-outage", "database-backends", BACKEND_LIVE,
                 [*BACKEND_MOCKED, "the outage is made by the harness"]) as record:
        _start(api, record)
        headers = api.signed_in()
        parent = api.parent(next_call_at=ago(seconds=5))
        record.data["db_before"] = api.snapshot()
        get = lambda: api.call("GET", "/api/parents", headers=headers).status_code  # noqa: E731
        api.control("outage", {"everything": True})
        record.equal("signed in during an outage: 503, never 401", get(), 503)
        record.equal("signing in during an outage", api.login().status_code, 503)
        api.control("outage")
        record.equal("back to normal", get(), 200)

        api.control("outage", {"only": ["system_controls"]})
        call = api.call("POST", f"/api/calls/trigger/{parent['id']}", headers=headers, json={})
        record.equal("stop switch unreadable: manual call refused", call.status_code, 503)
        api.tick()
        record.equal("and nothing is dialled", api.dials(), 0)
        api.control("outage")
        api.tick()
        record.equal("once readable again, the due call goes out", api.dials(), 1)
        record.data["db_after"] = api.snapshot()


def outage_at_call_end(run, api):
    with api.leg(run, "api-outage-at-call-end", "database-backends", BACKEND_LIVE,
                 [*BACKEND_MOCKED, "the outage is made by the harness",
                  "the end of the voice session is started by the harness",
                  "the summary model is unreachable"]) as record:
        _start(api, record)
        parent = api.parent()
        log = api.seed("call_logs", parent_id=parent["id"], status="in-progress")
        said = "Assistant: Namaste\nUser: haan maine nashta kar liya hai"
        record.data["db_before"] = api.snapshot()
        api.control("outage", {"everything": True})
        api.control("finalize", {"call_id": log["id"], "parent": parent, "transcript": said})
        time.sleep(5)  # longer than the short retries last
        api.control("outage")
        deadline = time.time() + 30
        while (stored := api.rows("call_logs")[0])["status"] != "completed" and time.time() < deadline:
            time.sleep(1)
        record.equal("saved once the database is back",
                     (stored["status"], stored["transcript"]), ("completed", said))
        record.equal("and the parent is not rung again",
                     (len(api.rows("call_logs")), api.dials(), api.state()["timers"]), (1, 0, []))
        record.data["db_after"] = api.snapshot()


def lost_answer(run, api):
    with api.leg(run, "api-lost-answer", "database-backends", BACKEND_LIVE,
                 [*BACKEND_MOCKED, "the lost answer is made by the harness", SHORT_RETRY]) as record:
        _start(api, record)
        headers = api.signed_in()
        api.parent(next_call_at=ago(seconds=5))
        api.tick()
        log = api.rows("call_logs")[0]
        record.data["db_before"] = api.snapshot()
        api.control("lose", {"table": "call_logs", "op": "update"})
        record.equal("the report is accepted", api.webhook(log, "no-answer").status_code, 200)
        record.equal("an answer was lost", api.state()["lost_answers_waiting"], 0)
        record.check("the retry still rings", api.wait_for_dials(2))

        other = api.parent(name="Vijay", phone_number="+919999900002")
        call = api.call("POST", f"/api/calls/trigger/{other['id']}", headers=headers, json={})
        log = next(row for row in api.rows("call_logs") if row["id"] == call.json()["log_id"])
        left = lambda: next(  # noqa: E731
            p["ad_hoc_calls_remaining"] for p in api.rows("parents") if p["id"] == other["id"])
        record.equal("a manual call takes one from the allowance", left(), 4)
        api.control("lose", {"table": "call_logs", "op": "update"})
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(lambda _: api.webhook(log, "no-answer"), range(8)))
        record.equal("every delivery is accepted", [a.status_code for a in answers], [200] * 8)
        record.equal("refunded once", left(), 5)
        record.data["db_after"] = api.snapshot()


# --- sign-in and what each account can reach ----------------------------------


def forged(secret: str = JWT_SECRET, algorithm: str = "HS256", **changes) -> str:
    moment = datetime.now(timezone.utc)
    claims = {"sub": USER_ID, "ver": 0, "iss": "namasteparent", "iat": moment,
              "exp": moment + timedelta(hours=1)} | changes
    return jwt.encode(claims, secret if algorithm != "none" else None, algorithm=algorithm)


def sign_in(run, api):
    with api.leg(run, "api-sign-in", "accounts-and-sign-in", BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        email, password = "new.member@example.com", "a-password-to-look-for"
        record.data["db_before"] = api.state()["tables"]["users"]
        record.equal("a fresh server takes new accounts", api.register(email, password).status_code, 201)
        record.equal("the same email again", api.register(email.upper(), password).status_code, 409)
        wrong = api.login(email, "not-the-password")
        unknown = api.login("nobody@example.com", password)
        record.equal("wrong password and unknown email look the same",
                     (wrong.status_code, wrong.json()), (unknown.status_code, unknown.json()))
        record.equal("and are refused", wrong.status_code, 401)
        token = api.login(email, password).json()["access_token"]
        me = lambda t: api.call("GET", "/api/auth/me", headers=bearer(t)).status_code  # noqa: E731
        record.equal("its token works", me(token), 200)
        record.equal("control: the forger itself works", me(forged()), 200)
        head, body, signature = token.split(".")
        other = jwt.encode({"sub": USER_ID}, "x" * 32).split(".")[1]
        for label, bad in {
            "expired": forged(exp=datetime.now(timezone.utc) - timedelta(minutes=1)),
            "signed with another secret": forged("another-secret-of-at-least-32-characters"),
            "unsigned (alg none)": forged(algorithm="none"),
            "altered": f"{head}.{other}.{signature}",
        }.items():
            record.equal(f"{label} token refused", me(bad), 401)

        stored = api.rows("user_credentials")[-1]["password_hash"]
        record.check("stored as an scrypt hash", stored.startswith("scrypt$16384$8$5$"), stored)
        files = api.state()["files"]
        if files:
            found = [Path(f).name for f in files if password.encode() in Path(f).read_bytes()]
            record.equal(f"password not in {len(files)} database file(s)", found, [])

        statuses = [api.login(email, "guess").status_code for _ in range(10)]
        record.equal("ten guesses refused", statuses, [401] * 10)
        record.equal("then locked, even for the right password", api.login(email, password).status_code, 429)

        api.control("settings", {"APP_ENV": "production"})
        users = len(api.rows("users"))
        record.equal("production: sign-up is closed by default",
                     api.register("intruder@example.com").status_code, 403)
        record.equal("and no account was made", len(api.rows("users")), users)
        api.control("settings", {"ALLOW_REGISTRATION": True})
        record.equal("unless opened on purpose", api.register("invited@example.com").status_code, 201)
        record.data["db_after"] = api.state()["tables"]["users"]


def user_isolation(run, api):
    with api.leg(run, "api-user-isolation", "accounts-and-sign-in",
                 BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        parent = api.parent()
        log = api.seed("call_logs", parent_id=parent["id"], status="completed", summary="private",
                       transcript="private", recording_url="https://recordings.invalid/private.wav")
        stranger = bearer(api.register("stranger@example.com").json()["access_token"])
        record.data["db_before"] = api.snapshot()
        listed = api.call("GET", "/api/parents", headers=stranger)
        record.equal("their own list is empty", (listed.status_code, listed.json()), (200, []))
        base = f"/api/parents/{parent['id']}"
        attempts = {
            "read call history": ("GET", f"{base}/logs", None),
            "read trends": ("GET", f"{base}/trends", None),
            "play a recording": ("GET", f"{base}/recordings/{log['id']}", None),
            "delete a recording": ("DELETE", f"{base}/recordings/{log['id']}", None),
            "change the number": ("PUT", base, {"phone_number": "+919999900009"}),
            "pause": ("POST", f"{base}/pause", {"paused_until": "2031-01-01T00:00:00Z"}),
            "remove": ("DELETE", base, None),
            "ring": ("POST", f"/api/calls/trigger/{parent['id']}", {}),
        }
        for label, (method, path, body) in attempts.items():
            response = api.call(method, path, headers=stranger, json=body)
            record.equal(f"cannot {label}", response.status_code, 403)
        record.equal("nothing changed", api.snapshot(), record.data["db_before"])
        record.equal("the owner still can",
                     api.call("GET", f"{base}/logs", headers=api.signed_in()).status_code, 200)
        record.data["db_after"] = api.snapshot()


def database_rules(run, api):
    with api.leg(run, "api-database-rules", "database-backends",
                 BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        headers = api.signed_in()
        add = lambda n: api.call(  # noqa: E731
            "POST", "/api/parents", headers=headers,
            json=new_parent(f"P{n}", f"+9199999001{n:02}")).status_code
        record.equal("first parent", add(1), 201)
        record.equal("same number twice", add(1), 409)
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = sorted(pool.map(add, range(2, 10)))
        record.equal("eight added at once: three more get in", statuses, [201] * 3 + [400] * 5)
        record.equal("four parents and no more", len(api.rows("parents")), 4)
        for parent in api.rows("parents"):
            api.seed("call_logs", parent_id=parent["id"], status="completed")
        record.data["db_before"] = api.state()["tables"]["parents"]
        record.equal("delete the account",
                     api.call("DELETE", "/api/user/account", headers=headers).status_code, 204)
        left = {name: len(rows) for name, rows in api.state()["tables"].items()
                if rows and name != "system_controls"}
        record.equal("nothing of theirs is left", left, {})
        record.equal("their token stops working",
                     api.call("GET", "/api/parents", headers=headers).status_code, 401)
        record.data["db_after"] = left


API_LEGS = [no_duplicate_calls, webhook_signature, no_answer_retry_cap, dropped_call_limit,
            manual_call_outside_hours, one_winner, restart_keeps_retry, database_outage,
            sign_in, user_isolation, database_rules, outage_at_call_end, lost_answer]


# --- the dashboard -----------------------------------------------------------


class Browser:
    def __init__(self, playwright, web: str, run: Path):
        self.playwright, self.web, self.run, self.blocked = playwright, web, run, []
        self.browser = browsers.start(playwright)
        self.context = None
        self.fresh()

    def fresh(self):
        """A browser with nothing stored: nobody signed in."""
        if self.context:
            self.context.close()
        self.context = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.context.route("**/*", self._guard)
        self.page = self.context.new_page()
        self.page.set_default_timeout(30_000)

    def _guard(self, route):
        """The dashboard may talk to this machine only. A `data:` or `blob:` address, which WebKit
        routes for a player, is already in the page and goes nowhere."""
        url = urlparse(route.request.url)
        host = url.hostname
        if url.scheme in ("data", "blob") or host in ("127.0.0.1", "localhost"):
            route.continue_()
        else:
            self.blocked.append(host)
            route.abort()

    def dashboard(self):
        page = self.page
        page.goto(f"{self.web}/dashboard")
        heading = page.get_by_role("heading", name="Your family")
        email = page.get_by_label("Email")
        heading.or_(email).first.wait_for()
        if email.is_visible():
            email.fill(EMAIL)
            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Sign in", exact=True).click()
        heading.wait_for()

    def shot(self, record, name: str):
        path = f"screenshots/{name}.png"
        self.page.screenshot(path=str(self.run / path), full_page=True)
        record.data["artifacts"].append(path)

    def sees(self, record, name: str, locator):
        try:
            locator.first.wait_for()
            record.check(name, True, locator.first.inner_text()[:200])
        except Exception as error:
            record.check(name, False, type(error).__name__)

    def open_parent(self, name: str):
        self.page.get_by_role("button", name=re.compile(rf"^{name}\s*,? view details")).click()
        region = self.page.get_by_role("region", name=f"Details for {name}")
        region.wait_for()
        return region


def status_today(run, api, ui):
    with leg(run, "ui-dashboard-status", "dashboard-family-status", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        parent = api.parent()
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(hours=2),
                 summary="Asha had poha and sounded cheerful.",
                 extracted_data={"vitality_score": 100, "mood": "good", "breakfast_items": ["poha"]})
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        region = ui.open_parent("Asha")
        card = region.get_by_role("region", name="Call Asha")
        ui.sees(record, "status is green", card.get_by_text("Nothing worrying", exact=True))
        ui.sees(record, "suggests something to ask", card.get_by_text("Something nice to ask about: The poha."))
        week = region.get_by_role("region", name="Seven days at a glance")
        ui.sees(record, "the week names its gaps", week.get_by_role("cell", name="no call"))
        href = region.get_by_role("link", name="Call Asha yourself").get_attribute("href")
        record.equal("own-call link dials the parent", href, "tel:+919999900001")
        ui.shot(record, "dashboard-status")
        record.data["db_after"] = api.snapshot()


def status_stale(run, api, ui):
    with leg(run, "ui-dashboard-stale-status", "dashboard-family-status", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        parent = api.parent()
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(days=6, hours=1),
                 extracted_data={"vitality_score": 100})
        api.seed("call_logs", parent_id=parent["id"], status="failed", created_at=ago(hours=1),
                 failure_reason="not_answered", summary="Call was not answered.")
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        region = ui.open_parent("Asha")
        ui.sees(record, "no longer green", region.get_by_text("No recent check-in", exact=True))
        ui.sees(record, "says how long", region.get_by_text("The last check-in was 6 days ago."))
        ui.sees(record, "says today's did not reach them",
                region.get_by_text("The latest check-in did not reach them."))
        record.equal("nothing green", region.get_by_text("Nothing worrying", exact=True).count(), 0)
        ui.shot(record, "dashboard-stale")
        record.data["db_after"] = api.snapshot()


def family_calls(run, api):
    with api.leg(run, "api-family-calls", "dashboard-family-status", BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        auth = api.signed_in()
        parent = api.parent()
        today = datetime.now(ZoneInfo(parent["timezone"])).date()
        path = f"/api/parents/{parent['id']}/family-calls"
        day = f"{path}/{today.isoformat()}"
        record.equal("starts with a goal of three days and nothing counted",
                     api.call("GET", path, headers=auth).json(), {"goal": 3, "days": []})
        first, second = (api.call("PUT", day, headers=auth) for _ in range(2))
        record.equal("talking twice in a day counts once",
                     ([first.status_code, second.status_code],
                      [talk["day"] for talk in second.json()["days"]] if second.is_success else None),
                     ([200, 200], [today.isoformat()]))
        record.equal("and is stored once", len(api.rows("family_calls")), 1)
        record.check("saying it again moves the moment on",
                     second.json()["days"][0]["created_at"] > first.json()["days"][0]["created_at"],
                     [first.json(), second.json()])
        record.equal("a day to come, or long gone, is refused",
                     [api.call("PUT", f"{path}/{today + timedelta(days=offset)}", headers=auth).status_code
                      for offset in (1, -36)], [422, 422])

        api.register("other@example.com")
        other = api.signed_in("other@example.com")
        refused = [api.call(method, url, headers=other).status_code
                   for method, url in (("GET", path), ("PUT", day), ("DELETE", day))]
        record.equal("another account can neither read nor change them",
                     (refused, len(api.rows("family_calls"))), ([403, 403, 403], 1))

        goal = lambda days: api.call("PUT", f"/api/parents/{parent['id']}",
                                     json={"weekly_call_goal": days}, headers=auth).status_code
        record.equal("the goal can be changed, within a week", (goal(5), goal(8), goal(0)), (200, 422, 422))
        record.equal("and is read back with the days", api.call("GET", path, headers=auth).json()["goal"], 5)
        record.equal("a day can be taken back",
                     (api.call("DELETE", day, headers=auth).json().get("days"), api.rows("family_calls")),
                     ([], []))
        record.data["db_after"] = api.snapshot()


def dose_answers(run, api):
    """A dose is a medicine, a meal and a day: from the end of one call to the next one's instructions."""
    with api.leg(run, "api-dose-answers", "prescriptions-and-reminders",
                 [*BACKEND_LIVE, "saving after a call", "loading what a call knows", "building its instructions"],
                 [*BACKEND_MOCKED, "Sarvam 105B's reading of the transcript (a fixed answer)",
                  "the end of the voice session is started by the harness"]) as record:
        _start(api, record)
        auth = api.signed_in()
        api.control("settings", {"SARVAM_LLM_BASE_URL": f"{api.base}/__verify__/sarvam/llm"})

        def family(number: int, hour: int, **medicines) -> dict:
            """A parent with a confirmed prescription, where it is about `hour` o'clock."""
            parent = api.parent(name=f"Asha {number}", phone_number=f"+9199999000{number:02}",
                                timezone=zone_at(hour), takes_medications=False)
            paper = api.seed("prescriptions", parent_id=parent["id"], kind="prescription",
                             status="confirmed", draft={})
            for title, slots in medicines.items():
                api.seed("care_reminders", parent_id=parent["id"], prescription_id=paper["id"],
                         kind="medicine", title=title.replace("_", " "), slots=slots,
                         starts_on="2026-01-01")
            return parent

        def next_call(parent: dict) -> dict:
            return api.control(f"next-call/{parent['id']}")

        def told(parent: dict, label: str) -> str:
            prompt = next_call(parent)["prompt"]
            return next((line for line in prompt.splitlines() if line.startswith(f"{label}:")), "")

        def heard(parent: dict, *answers, yes=()) -> dict:
            """A call in which the parent says a plain yes to our own question about each
            (name, meal) in `yes`, and the model reads these answers off the transcript."""
            medicines = [dict(zip(("name", "dose", "answer"), answer)) for answer in answers]
            api.control("note", {"concerns": [], "medicines": medicines})
            call = next_call(parent)
            context = call["context"]
            asked = [ask["question"] for ask in call["asks"] if (ask["name"], ask["dose"]) in yes]
            record.check("the call has a question for each dose the parent says yes to",
                         len(asked) == len(yes), str(call["asks"]))
            context["test_responses"] = [ask["key"] for ask in call["asks"] if (ask["name"], ask["dose"]) in yes]
            said = ["Assistant: dawai li?", "User: haan maine dawai le li hai"]
            for question in asked:
                said += [f"Assistant: {question}", "User: हाँ"]
            said.append("Assistant: ठीक है।")
            log = api.seed("call_logs", parent_id=parent["id"], status="in-progress")
            api.control("finalize", {"call_id": log["id"], "parent": context, "transcript": "\n".join(said)})
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                listed = api.call("GET", f"/api/parents/{parent['id']}/logs", headers=auth).json()
                found = next(call for call in listed if call["id"] == log["id"])
                if found["status"] == "completed":
                    return found
                time.sleep(0.2)
            raise TimeoutError("the call was not finished")

        def day_row(parent: dict) -> dict:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                rows = [r for r in api.rows("parent_daily_metrics") if r["parent_id"] == parent["id"]]
                if rows:
                    return rows[0]
                time.sleep(0.2)
            raise TimeoutError("the day has no row")

        def settled(parent: dict, status: str) -> dict:
            """The day's row, once it says `status` or a few seconds have passed."""
            deadline = time.monotonic() + 10
            while (row := day_row(parent))["raw_report"].get("medicine_status") != status:
                if time.monotonic() > deadline:
                    break
                time.sleep(0.2)
            return row

        doses = lambda log: [[a["name"], a["answer"]] for a in log["medicine_answers"]]

        # Two medicines after breakfast, one answered (#72), its name spelled a little differently.
        both = family(1, 10, Metformin=["after_breakfast"], Amlodipine=["after_breakfast"])
        log = heard(both, ("Medformin", "breakfast", "took it"), ("Amlodipine", "breakfast", "took it"),
                    yes=[("Metformin", "breakfast")])
        record.equal("a yes closes only our question and the reader cannot mark another dose taken",
                     doses(log), [["Metformin", "not verified"], ["Amlodipine", "no answer"]])
        record.equal("one of two answered is not 'taken'", log["medicine_status"], "unknown")
        row = day_row(both)
        record.equal("and the chart leaves the day open", row["medication_score"], None)
        asked = told(both, "medicines_to_ask_about")
        record.check("the next call asks about the other, and not the one answered",
                     "Amlodipine" in asked and "Metformin" not in asked, asked)

        log = heard(both, ("Amlodipine", "breakfast", "will take it later"))
        record.check("'later' is not an answer: it is asked again",
                     "Amlodipine" in told(both, "medicines_to_ask_about"),
                     told(both, "medicines_to_ask_about"))
        heard(both, ("Amlodipine", "breakfast", "took it"), yes=[("Amlodipine", "breakfast")])
        row = settled(both, "pending")
        record.equal("later outranks an unverified response",
                     (row["raw_report"]["medicine_status"], row["medication_score"]), ("pending", None))
        record.check("later still needs asking", "Amlodipine" in told(both, "medicines_to_ask_about"))

        # A morning dose taken and an evening one due (#71), with the day's row saying "Medicine taken".
        twice = family(2, 22, BP_tablet=["after_breakfast", "after_dinner"])
        today = datetime.now(ZoneInfo(twice["timezone"])).date()
        api.seed("call_logs", parent_id=twice["id"], status="completed", created_at=ago(hours=12),
                 extracted_data={"medicine_status": "taken", "medicine_answers": [
                     {"name": "BP tablet", "dose": "breakfast", "answer": "took it"}]})
        api.seed("parent_daily_metrics", parent_id=twice["id"], date=today.isoformat(),
                 coverage_report={"known_today": ["Medicine taken"]}, raw_report={})
        asked, known = told(twice, "medicines_to_ask_about"), told(twice, "already_known_today")
        record.check("the evening dose is asked about", "this evening after dinner" in asked, asked)
        record.check("and the morning one is named as known",
                     "BP tablet (this morning after breakfast): took it" in known, known)
        record.check("never 'Medicine taken' beside a request to ask", "Medicine taken" not in known, known)

        # Last night's tablet forgotten, tonight's taken (#75).
        night = family(3, 22, BP_tablet=["after_dinner"])
        today = datetime.now(ZoneInfo(night["timezone"])).date()
        yesterday = (today - timedelta(days=1)).isoformat()
        forgot = {"name": "BP tablet", "dose": "dinner", "answer": "forgot it"}
        earlier = api.seed("call_logs", parent_id=night["id"], status="completed",
                           created_at=ago(hours=12), extracted_data={"medicine_answers": [forgot]})
        api.seed("parent_daily_metrics", parent_id=night["id"], date=today.isoformat(),
                 raw_report={"medicine_status": "missed",
                             "medicine_answers": [forgot | {"day": yesterday}]})
        listed = api.call("GET", f"/api/parents/{night['id']}/logs", headers=auth).json()
        record.equal("a call saved without days is given them when read",
                     [a["day"] for c in listed if c["id"] == earlier["id"] for a in c["medicine_answers"]],
                     [yesterday])
        record.check("a forgotten dose is not asked again, and tonight's is",
                     "this evening after dinner" in told(night, "medicines_to_ask_about")
                     and "last night" not in told(night, "medicines_to_ask_about"),
                     told(night, "medicines_to_ask_about"))
        heard(night, ("BP tablet", "dinner", "took it"), yes=[("BP tablet", "dinner")])
        row = settled(night, "missed")
        record.equal("last night's forgotten tablet is still there, beside tonight's",
                     [[a["day"], a["answer"]] for a in row["raw_report"]["medicine_answers"]],
                     [[yesterday, "forgot it"], [today.isoformat(), "not verified"]])
        record.equal("a miss stays missed", row["medication_score"], 0.0)

        # Two confirmed names as close as each other (#66 must not make #51 worse).
        close = family(4, 10, Losar=["after_breakfast"], Losac=["after_breakfast"])
        log = heard(close, ("Losat", "breakfast", "forgot it"))
        record.equal("two confirmed names as close as each other: neither is matched",
                     sorted(doses(log)), [["Losac", "no answer"], ["Losar", "no answer"], ["Losat", "forgot it"]])
        kept = api.rows("parent_daily_metrics")

        # One call a day (Review 9). An account holds four parents, so these start from a clean one.
        def afresh() -> dict:
            api.restore()
            api.control("settings", {"SARVAM_LLM_BASE_URL": f"{api.base}/__verify__/sarvam/llm"})
            return api.signed_in()

        auth = afresh()
        today = datetime.now(ZoneInfo(zone_at(10))).date()
        back = lambda n: (today - timedelta(days=n)).isoformat()

        def open_at(parent: dict, day: str, meal: str, *hours: int) -> None:
            """Earlier calls, so many hours ago, that each asked about a dose and heard nothing."""
            for before in hours:
                api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(hours=before),
                         extracted_data={"medicine_answers": [
                             {"name": "Metformin", "dose": meal, "answer": "no answer", "day": day}]})

        once = family(5, 10, Metformin=["after_breakfast"])
        open_at(once, back(1), "breakfast", 24)
        asked = told(once, "medicines_to_ask_about")
        record.check("a dose left open yesterday is asked once more at the same hour today",
                     "yesterday after breakfast, this morning after breakfast" in asked, asked)
        twice_asked = family(6, 10, Metformin=["after_dinner"])
        open_at(twice_asked, back(2), "dinner", 36, 24)
        asked = told(twice_asked, "medicines_to_ask_about")
        record.check("and on a third day it is left alone",
                     "last night" in asked and "night before last" not in asked, asked)

        later = family(7, 10, Metformin=["after_breakfast", "after_dinner"])
        log = heard(later, ("Metformin", "breakfast", "took it"), ("Metformin", "dinner", "will take it later"),
                    yes=[("Metformin", "breakfast")])
        record.equal("'later' is about tonight's dose, and last night's stays open",
                     sorted([a["day"], a["dose"], a["answer"]] for a in log["medicine_answers"]),
                     [[back(1), "dinner", "no answer"], [back(0), "breakfast", "not verified"],
                      [back(0), "dinner", "due later"]])

        general = family(8, 10, Amlodipine=["after_breakfast"])
        log = heard(general, ("BP tablet", "breakfast", "forgot it"))
        record.equal("'BP tablet' is the one medicine there is to hear of",
                     doses(log), [["Amlodipine", "forgot it"]])

        auth = afresh()
        late = family(9, 10, Metformin=["after_dinner"])
        api.seed("parent_daily_metrics", parent_id=late["id"], date=back(1), raw_report={
            "medicine_status": "unknown", "medicine_answers": [
                {"name": "Metformin", "dose": "dinner", "answer": "no answer", "day": back(1)}]})
        heard(late, ("Metformin", "dinner", "took it"), yes=[("Metformin", "dinner")])

        def status_on(day: str) -> str | None:
            deadline = time.monotonic() + 10
            while True:
                row = next((r for r in api.rows("parent_daily_metrics")
                            if r["parent_id"] == late["id"] and r["date"] == day), None)
                status = row and row["raw_report"]["medicine_answers"][0]["answer"]
                if status == "not verified" or time.monotonic() > deadline:
                    return status
                time.sleep(0.2)

        record.equal("an answer given today closes the dose on its own day", status_on(back(1)), "not verified")

        spelt = family(10, 10, Metformin=["after_breakfast"], Amlodipine=["after_breakfast"])
        log = heard(spelt, ("Medformin", "breakfast", "forgot it"))
        record.equal("a name spelled a little differently is the confirmed medicine, and the other has no answer",
                     doses(log), [["Metformin", "forgot it"], ["Amlodipine", "no answer"]])
        record.data["db_after"] = {"metrics": kept + api.rows("parent_daily_metrics")}


CALL_112 = "If this is happening now, call 112."
KNEE, CHEST = "knee pain since yesterday", "chest pain"
SAID = "\n".join([
    "Assistant: Seene mein dard to nahi?",
    "User: ghutne mein kal se dard hai",
    "Assistant: Aur neend kaisi rahi?",
    "User: neend theek thi",
])


def note_evidence(run, api):
    """After a call, the parent's line behind each worry, and nothing that is not theirs."""
    with api.leg(run, "api-note-evidence", "dashboard-family-status",
                 [*BACKEND_LIVE, "saving after a call", "the Decisions client over a real socket"],
                 [*BACKEND_MOCKED, "Sarvam 105B's note (a fixed answer)",
                  "Sarvam's Decisions API (a stand-in built to its documentation)",
                  "the end of the voice session is started by the harness"]) as record:
        _start(api, record)
        auth = api.signed_in()
        api.control("settings", {"SARVAM_LLM_BASE_URL": f"{api.base}/__verify__/sarvam/llm"})
        parent = api.parent()

        def finished(picks=None, worries=(KNEE, CHEST), said=SAID, **fault) -> dict:
            """A call ended as the agent ends it, as the family then reads it."""
            api.control("note", {"concerns": list(worries)})
            api.control("decisions", {"answers": picks or {}, "status": 200, "raw": None, **fault})
            log = api.seed("call_logs", parent_id=parent["id"], status="in-progress")
            api.control("finalize", {"call_id": log["id"], "parent": parent, "transcript": said})
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                listed = api.call("GET", f"/api/parents/{parent['id']}/logs", headers=auth).json()
                found = next(call for call in listed if call["id"] == log["id"])
                if found["status"] == "completed" and not found["evidence_pending"]:
                    return found
                time.sleep(0.2)
            raise TimeoutError("the call was not finished")

        asked = lambda: api.state()["decisions"]
        log = finished({KNEE: ["line_1", 0.93]})
        record.equal("the worry that was said has its line, the other is not found", log["evidence"],
                     [{"concern": KNEE, "line": 1}, {"concern": CHEST, "line": None}])
        first = list(asked()[-1]["questions"].values())[0]["criteria"] if asked() else {}
        record.equal("each line is offered with what it answered", first.get("line_1"),
                     'Asked "Seene mein dard to nahi?", the parent said: "ghutne mein kal se dard hai"')
        offered = [list(q["criteria"]) for q in asked()[-1]["questions"].values()] if asked() else []
        record.equal("only the parent's lines are offered", offered, [["line_1", "line_3", "none"]] * 3)
        record.equal("an unsure answer is not shown as their words",
                     finished({KNEE: ["none", 0.5]})["evidence"][0], {"concern": KNEE, "line": None})
        # Half on one line, a quarter on another: no line has most of it, and they surely said it.
        record.equal("a worry shared between two lines is still theirs",
                     finished({KNEE: ["line_1", 0.5]})["evidence"][0], {"concern": KNEE, "line": 1})
        record.equal("nothing is shown for the family where none of their lines is for them", log.get("family_line"), None)
        record.equal("the line for their family is theirs, by number",
                     finished({"family": ["line_3", 0.9]}).get("family_line"), {"line": 3})
        record.equal("an unsure answer gives the family no line",
                     finished({"family": ["line_3", 0.3]}).get("family_line"), None)
        record.equal("the companion's line is never the one for the family",
                     finished({"family": ["line_0", 0.9]}).get("family_line"), None)
        log = finished({"family": ["line_1", 0.9]}, worries=())
        record.equal("a call with no worry is still asked about the family",
                     (log.get("family_line"), list(asked()[-1]["questions"])), ({"line": 1}, ["family"]))

        def waiting(minutes: int) -> bool:
            """Whether a call whose check began this long ago is still waited for."""
            mark = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
            log = api.seed("call_logs", parent_id=parent["id"], status="completed",
                           extracted_data={"concerns": [KNEE], "evidence_pending": mark})
            listed = api.call("GET", f"/api/parents/{parent['id']}/logs", headers=auth).json()
            return next(call for call in listed if call["id"] == log["id"])["evidence_pending"]

        record.equal("a check that has just begun is waited for", waiting(2), True)
        record.equal("a check cut short is not waited for past ten minutes", waiting(11), False)
        for label, fault in (("refused", {"status": 500}), ("malformed", {"raw": "not json"})):
            log = finished(**fault)
            record.equal(f"a {label} answer leaves the note as it was",
                         (log["status"], log["concerns"], log["evidence"]), ("completed", [KNEE, CHEST], []))
        before = len(asked())
        api.control("settings", {"NOTE_EVIDENCE": False})
        log = finished()
        record.equal("switched off, nothing is sent", (len(asked()), log["evidence"]), (before, []))
        record.data["db_after"] = api.snapshot()


def care_truth(run, api, ui):
    """What the card and the week must never get wrong, one scene each."""
    with leg(run, "ui-care-truth", "dashboard-family-status", UI_LIVE, UI_MOCKED) as record:
        def scene(*calls, talked_first: bool = False, clock: bool = False, transcript: str | None = None,
                  **values):
            """A parent with these calls, their card open. Each call is (when, what the note says)."""
            _start(api, record)
            ui.fresh()
            parent = api.parent(**values)
            if talked_first:
                today = datetime.now(ZoneInfo(parent["timezone"])).date()
                api.call("PUT", f"/api/parents/{parent['id']}/family-calls/{today}", headers=api.signed_in())
                time.sleep(1)  # the check-in below is later than the talk
            for when, said in calls:
                said = dict(said)
                summary = said.pop("summary", None)
                api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=when or ago(),
                         summary=summary, transcript=transcript, extracted_data={"vitality_score": 100, **said})
            if clock:
                ui.page.clock.install()
            ui.dashboard()
            region = ui.open_parent("Asha")
            card = region.get_by_role("region", name=re.compile("^Call Asha"))
            card.get_by_text(re.compile("^You talked on")).wait_for()
            # The card is drawn before the history arrives, and the week only after it (#81).
            region.get_by_role("region", name="Seven days at a glance").wait_for()
            return parent, region, card

        def green(cell) -> bool:
            return "emerald" in (cell.get_attribute("class") or "")

        _, region, card = scene(
            (None, {"mood": "not feeling well", "mood_score": 2,
                    "sleep": "Did not sleep well due to knee pain", "sleep_score": 2}),
            (ago(days=1), {"mood": "very cheerful", "sleep": "slept well"}))
        week = region.get_by_role("region", name="Seven days at a glance")
        graded = week.locator("tbody tr").first.locator("td")
        texts = graded.all_inner_texts()
        record.check("the week colours mood and sleep by the note's grade",
                     texts[0] == "low" and texts[-1] == "poor" and not green(graded.first), texts)
        ungraded = [week.get_by_role("cell", name=words, exact=True) for words in ("very cheerful", "slept well")]
        record.check("words without a grade are never green",
                     all(cell.count() == 1 and not green(cell) for cell in ungraded),
                     week.locator("tbody tr").nth(1).inner_text())

        _, _, card = scene((ago(days=1), {"concerns": ["chest pain since morning"]}),
                           (None, {"breakfast_items": ["idli"]}))
        record.check("yesterday's chest pain is still on the card",
                     card.get_by_text(CALL_112).count() == 1
                     and card.get_by_text("Nothing worrying").count() == 0, card.inner_text()[:300])
        card.get_by_role("button", name="We talked today").click()
        ui.sees(record, "a talk since is counted", card.get_by_text("You talked today."))
        record.equal("and the older news goes once the family has talked since", card.get_by_text(CALL_112).count(), 0)

        _, _, card = scene((None, {"concerns": ["chest pain"]}), talked_first=True)
        record.equal("a talk before the news does not cover it", card.get_by_text("You have talked since").count(), 0)
        again = card.get_by_role("button", name="We talked again")
        record.check("and the family can say they talked again", again.count() == 1, card.inner_text()[:300])
        if again.count():
            again.click()
        ui.sees(record, "talking again covers it", card.get_by_text("You have talked since"))

        _, _, card = scene((None, {"concerns": ["fall in the bathroom"]}))
        record.equal("a fall put as a noun is urgent", card.get_by_text(CALL_112).count(), 1)

        parent, region, card = scene((None, {}))
        auth = api.signed_in()
        today = datetime.now(ZoneInfo(parent["timezone"])).date()
        for back in range(5):
            api.call("PUT", f"/api/parents/{parent['id']}/family-calls/{today - timedelta(days=back)}", headers=auth)
        ui.dashboard()
        card = ui.open_parent("Asha").get_by_role("region", name=re.compile("^Call Asha"))
        ui.sees(record, "more days than the aim reads as done",
                card.get_by_text("You talked on 5 days this week. Your aim is 3: done."))

        _, region, card = scene((None, {"breakfast_items": ["idli"]}), clock=True)
        card.get_by_role("button", name="We talked today").click()
        card.get_by_text("You talked today.").wait_for()
        rows = region.get_by_role("region", name="Seven days at a glance").locator("tbody tr")
        # The date moves on with no timer run, as when a laptop wakes: only what reads the clock sees it.
        ui.page.clock.set_system_time(datetime.now(timezone.utc) + timedelta(days=1))
        ui.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        time.sleep(0.5)
        record.check("a tab looked at the next day lets the new day be counted",
                     card.get_by_role("button", name="We talked today").count() == 1
                     and "no call" in rows.first.inner_text() and "1 meal" in rows.nth(1).inner_text(),
                     rows.all_inner_texts()[:3])
        ui.page.clock.set_system_time(datetime.now(timezone.utc) + timedelta(days=2))
        region.get_by_role("button", name="Refresh").click()
        time.sleep(1)
        record.check("calls loaded again bring the new day", "1 meal" in rows.nth(2).inner_text(),
                     rows.all_inner_texts()[:3])

        try:
            _, _, card = scene((None, {
                "medicine_status": "missed", "medicines_pending": [""],
                "medicine_answers": [{"name": "", "dose": "dinner", "answer": "forgot it"}]}))
            card.get_by_text(re.compile("^Forgot a medicine")).wait_for(timeout=5_000)
            record.check("a medicine without a name is shown", True)
        except Exception as error:  # the fault this guards against takes the whole page down
            record.check("a medicine without a name is shown", False, type(error).__name__)

        _, region, card = scene((None, {
            "summary": "Asha spoke of her knee.", "concerns": ["knee pain", "cough", "back pain"],
            "evidence": [{"concern": "knee pain", "line": 1}, {"concern": "cough", "line": None},
                         {"concern": "back pain", "line": 0}]}), transcript=SAID)
        ui.sees(record, "the card quotes the parent's own line",
                card.get_by_text("“ghutne mein kal se dard hai”"))
        record.check("a worry not found in their words is said so",
                     card.get_by_text("We could not find “cough” in Asha's own words.").count() == 1,
                     card.inner_text()[:600])
        region.get_by_text("Please check:").wait_for()  # the call history, open at first
        record.check("the call's note quotes it too",
                     region.get_by_text("“ghutne mein kal se dard hai”").count() == 2)
        record.equal("the companion's line is never quoted as theirs",
                     region.get_by_role("blockquote").filter(has_text="dard to nahi").count(), 0)

        _, _, card = scene((None, {"concerns": ["chest pain"], "evidence": [{"concern": "chest pain", "line": 1}]}),
                           transcript="Assistant: Seene mein dard hai?\nUser: haan ji")
        card.get_by_role("blockquote").first.wait_for()
        record.equal("a bare yes is shown with what was asked, and the question is not put in their mouth",
                     (card.get_by_text("Asha, our caller, asked:").count(),
                      card.get_by_text("Seene mein dard hai?", exact=True).count(),
                      card.get_by_role("blockquote").all_inner_texts()), (1, 1, ["“haan ji”"]))

        found = {"concerns": ["knee pain"], "evidence": [{"concern": "knee pain", "line": 1}]}
        missed = {"concerns": ["knee pain"], "evidence": [{"concern": "knee pain", "line": None}]}
        for label, earlier in (("earlier today", ago(minutes=2)), ("the day before", ago(days=1))):
            _, _, card = scene((earlier, found), (ago(minutes=1), missed), transcript=SAID)
            card.get_by_text("From the check-in:").first.wait_for()
            record.check(f"a line found {label} is not traded for none found",
                         card.get_by_text("“ghutne mein kal se dard hai”").count() == 1
                         and card.get_by_text("We could not find").count() == 0, card.inner_text()[:600])

        _, _, card = scene((None, {"social_isolation_check": "No visitors today", "mood_score": 4}))
        record.equal("being alone is not offered as something nice",
                     card.get_by_text("Something nice to ask about").count(), 0)
        ui.shot(record, "care-truth")
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))


def care_brief(run, api, ui):
    with leg(run, "ui-care-brief", "dashboard-family-status", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        parent = api.parent(language="ta-IN", takes_medications=True)
        stairs, theirs = "trouble climbing stairs", "என் பேத்தி phone பண்ணா."
        for when, worries, summary in (
            (ago(days=1, hours=1), ["knee pain", stairs], "Knee pain since the morning."),
            (ago(hours=1), ["knee pain", "a cough", stairs],
             "Takes Amlodipine 5 mg. Says to ring the neighbour on +91 99999 00002."),
        ):
            api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=when,
                     summary=summary, transcript=f"Assistant: எப்படி இருக்கீங்க?\nUser: {theirs}",
                     extracted_data={"concerns": worries, "breakfast_items": ["idli"]} | (
                         {"medicine_answers": [{"name": "Amlodipine", "dose": "breakfast", "answer": "no answer"}],
                          "family_line": {"line": 1}} if "a cough" in worries else {}))
        record.data["db_before"] = api.snapshot()
        table = json.loads((_REPOSITORY / "frontend/src/lib/first_sentences.json").read_text(encoding="utf-8"))
        ready = table["knee-stairs"]["ta-IN"]["text"]
        ui.dashboard()
        # Looked for first: a card that names a sentence the table lacks takes the whole page with it.
        ui.sees(record, "the first thing to say is ready in their language, from the table", ui.page.get_by_text(ready))
        region = ui.open_parent("Asha")
        card = region.get_by_role("region", name="Call Asha about this")
        ui.sees(record, "two days of the same worry are one reason", card.get_by_text("Knee pain, two days running"))
        ui.sees(record, "one day's worry is shown", card.get_by_text("A cough", exact=True))
        record.equal("and is not called recurring",
                     card.get_by_text(re.compile(r"cough.*(running|of the last)", re.I)).count(), 0)
        week = region.get_by_role("region", name="Seven days at a glance")
        ui.sees(record, "a dose asked about and not answered is named on the card",
                card.get_by_text(re.compile(r"We don't know if \w+ took Amlodipine")))
        ui.sees(record, "a dose asked about and not answered is not known",
                week.get_by_role("cell", name="not known"))
        ui.sees(record, "and the call says which", region.get_by_text("no answer about Amlodipine"))
        record.equal("five days without a call say so, and nothing else",
                     week.get_by_role("row").filter(has_text="no call").count(), 5)
        ui.sees(record, "beside the English", card.get_by_text(table["knee-stairs"]["en"]))
        ui.sees(record, "what a machine translated is marked on the card", card.get_by_text("Machine translated."))
        card.get_by_role("button", name="Say it in Tamil").first.click()
        ui.sees(record, "a sentence the table lacks is translated when asked",
                card.get_by_text("How have you been since we last spoke?").filter(has_text="தமிழ்"))
        ui.sees(record, "with its English letters", card.locator('p[lang="ta-Latn"]'))
        card.get_by_role("button", name="Hear it").first.click()
        try:
            card.locator("audio").first.wait_for(timeout=10_000)
            record.equal("and yours can be heard", api.state()["speeches"][-1]["text"], ready)
        except Exception as error:
            record.check("and yours can be heard", False, type(error).__name__)
        ui.sees(record, "one line of theirs for the family", card.get_by_text(theirs))
        record.equal("with nothing said about why", card.get_by_text("because you").count(), 0)
        # A short answer and what she was asked, both written by one tap. The family's line is the last quote.
        family = card.locator("div.border-l-4").last
        before = family.locator('p[lang="ta-Latn"]').count()
        asked_before = len(api.state()["transliterations"])
        tap = family.get_by_role("button", name="Show in English letters")
        if tap.count():
            tap.click()
        try:
            family.locator('p[lang="ta-Latn"]').nth(1).wait_for(timeout=10_000)
        except Exception:
            pass  # the check below says what there was
        record.equal("one tap writes a short answer and what she was asked in English letters",
                     (before, family.locator('p[lang="ta-Latn"]').count(),
                      sorted(one["input"] for one in api.state()["transliterations"][asked_before:])),
                     (0, 2, sorted([theirs, "எப்படி இருக்கீங்க?"])))
        record.equal("and the question is still marked as Asha's",
                     (family.get_by_text("Asha, our caller, asked:").count(),
                      family.get_by_role("blockquote").all_inner_texts()), (1, [f"“{theirs}”"]))

        card.get_by_role("button", name="We talked today").click()
        ui.sees(record, "a call of your own is counted", card.get_by_text("You talked on 1 day this week. Your aim is 3, with 2 to go."))
        card.get_by_label("Aim").select_option("5")
        ui.sees(record, "the goal can be changed", card.get_by_text("You talked on 1 day this week. Your aim is 5, with 4 to go."))
        record.equal("both are stored",
                     (len(api.rows("family_calls")), api.rows("parents")[0]["weekly_call_goal"]), (1, 5))

        card.get_by_role("button", name="A note for the family").click()
        note = ui.page.get_by_role("dialog", name="A note about Asha")
        ui.sees(record, "the note says who wrote it", note.get_by_text("Written by an AI"))
        text = note.inner_text()
        record.check("the note has the reason", "Knee pain, two days running" in text, text)
        record.check("and no phone number", not re.search(r"\d[\d ]{7,}\d", text), text)
        record.check("and no medicine strength", "5 mg" not in text, text)
        ui.shot(record, "care-note")
        note.get_by_role("button", name="Close").click()
        ui.page.set_viewport_size({"width": 360, "height": 780})
        width = ui.page.evaluate("document.documentElement.scrollWidth")
        record.check("fits a phone without sideways scrolling", width <= 360, width)
        ui.shot(record, "care-phone")

        # Good news but for one dose, and a miss told a day late (Review 9).
        ui.page.set_viewport_size({"width": 1280, "height": 900})
        api.restore()
        parent = api.parent(language="ta-IN", takes_medications=True)
        day = datetime.now(ZoneInfo(parent["timezone"])).date()
        night = {"name": "Metformin", "dose": "dinner", "day": (day - timedelta(days=1)).isoformat()}
        fine = {"mood": "cheerful", "mood_score": 4, "breakfast_items": ["idli"]}
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(minutes=5),
                 extracted_data=fine | {"medicine_answers": [night | {"answer": "no answer"}]})
        ui.dashboard()
        card = ui.open_parent("Asha").get_by_role("region", name="Call Asha about this")
        ui.sees(record, "an open dose is named with what to ask",
                card.get_by_text(re.compile(r"We don't know if \w+ took Metformin")))
        record.equal("and the card does not say that nothing is worrying",
                     card.get_by_text("Nothing worrying", exact=True).count(), 0)
        api.restore()
        parent = api.parent(language="ta-IN", takes_medications=True)
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(minutes=5),
                 extracted_data=fine | {"medicine_status": "missed", "medicine_answers": [night | {"answer": "forgot it"}]})
        ui.dashboard()
        week = ui.open_parent("Asha").get_by_role("region", name="Seven days at a glance")
        rows = week.get_by_role("row")
        ui.sees(record, "the week is drawn", rows.filter(has_text="missed").first)
        record.equal("a miss told a day late is shown on the day of its dose",
                     rows.filter(has_text="no call").filter(has_text="missed").count(), 1)

        # The history cannot be loaded: the button to call is still there, and still counts (#81).
        ui.page.set_viewport_size({"width": 1280, "height": 900})
        api.restore()
        parent = api.parent(language="ta-IN")
        ui.page.route("**/api/parents/*/logs*", lambda route: route.fulfill(
            status=503, content_type="application/json", body='{"detail": "The history is not available."}'))
        ui.dashboard()
        card = ui.open_parent("Asha").get_by_role("region", name="Call Asha")
        ui.sees(record, "without its history the card says why it has no reasons",
                card.get_by_text("Their call history could not be loaded"))
        dial = card.get_by_role("link", name="Call Asha yourself")
        record.equal("and still dials", dial.get_attribute("href", timeout=5000) if dial.count() else None,
                     "tel:+919999900001")
        record.equal("without saying there was no check-in",
                     card.get_by_text("no completed check-in").count(), 0)
        if card.count():
            card.get_by_role("button", name="We talked today").click()
        ui.sees(record, "and a call of your own is still counted", card.get_by_text("You talked on 1 day this week."))
        ui.shot(record, "care-without-history")
        ui.page.unroute("**/api/parents/*/logs*")
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        record.data["db_after"] = api.snapshot()


def add_parent(run, api, ui):
    with leg(run, "ui-add-parent", "add-family-and-schedule", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        page = ui.page
        page.get_by_role("button", name="Add parent").click()
        dialog = page.get_by_role("dialog", name="Add a parent")
        dialog.get_by_label("Their name").fill("Meera")
        dialog.get_by_label("Your name, as they know you").fill("Ravi")
        dialog.get_by_label("Their phone number").fill("+919999900002")
        dialog.get_by_label("Daily call time").fill("10:30")
        dialog.get_by_label("Their time zone").select_option(zone_near(13))
        dialog.get_by_role("button", name="Add parent").click()
        ui.sees(record, "consent is required",
                dialog.get_by_text("Please confirm they are happy to receive these calls."))
        record.equal("nothing saved without consent", len(api.rows("parents")), 0)
        dialog.get_by_role("checkbox", name=re.compile("I have asked them")).check()
        dialog.get_by_role("button", name="Add parent").click()
        ui.sees(record, "confirmation shown", page.get_by_text("Meera has been added."))
        rows = api.rows("parents")
        record.equal("one parent saved", len(rows), 1)
        record.check("consent time and next call stored",
                     bool(rows and rows[0].get("consent_confirmed_at") and rows[0].get("next_call_at")))
        ui.shot(record, "add-parent")
        record.data["db_after"] = api.snapshot()


def change_schedule(run, api, ui):
    with leg(run, "ui-change-schedule", "add-family-and-schedule", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        api.parent()
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        ui.page.get_by_role("button", name=re.compile(r"Schedule\s*calls for Asha")).click()
        dialog = ui.page.get_by_role("dialog", name="Calls for Asha")
        dialog.get_by_label("Daily call time").fill("18:30")
        dialog.get_by_role("button", name="Save time").click()
        ui.sees(record, "saved", dialog.get_by_text("Schedule saved."))
        record.equal("new time stored", api.rows("parents")[0]["daily_call_time"], "18:30")
        ui.shot(record, "change-schedule")
        record.data["db_after"] = api.snapshot()


def check_in_now(run, api, ui):
    with leg(run, "ui-check-in-now", "add-family-and-schedule", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        api.parent()
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        ui.page.get_by_role("button", name=re.compile(r"Check in now\s*with Asha")).click()
        ui.sees(record, "confirmation shown", ui.page.get_by_text("The companion is calling Asha now."))
        logs = api.rows("call_logs")
        record.equal("one dial and one manual record", (api.dials(), len(logs), logs[0]["is_ad_hoc"]),
                     (1, 1, True))
        record.equal("one manual call spent", api.rows("parents")[0]["ad_hoc_calls_remaining"], 4)
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        ui.shot(record, "check-in-now")
        record.data["db_after"] = api.snapshot()


def register_and_sign_in(run, api, ui):
    with leg(run, "ui-register-and-sign-in", "accounts-and-sign-in", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ui.fresh()
        page, password = ui.page, "browser-made-password"
        heading = page.get_by_role("heading", name="Your family")
        sign_in_heading = page.get_by_role("heading", name="Sign in")
        record.data["db_before"] = api.state()["tables"]["users"]

        response = page.goto(f"{ui.web}/dashboard")
        ui.sees(record, "signed out: sent to sign in", sign_in_heading)
        record.equal("pages forbid framing", response.headers.get("x-frame-options"), "DENY")
        page.get_by_role("button", name="Create a new account").click()
        page.get_by_label("Email").fill("browser.user@example.com")
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name="Create account").click()
        ui.sees(record, "registered and on the dashboard", heading)
        record.equal("account stored", len(api.rows("users")), 2)
        page.reload()
        ui.sees(record, "a reload stays signed in", heading)
        page.goto(f"{ui.web}/dashboard/settings")
        ui.sees(record, "settings opens directly", page.get_by_role("heading", name="Settings"))

        page.goto(f"{ui.web}/dashboard")
        page.get_by_role("button", name="Sign out").click()
        ui.sees(record, "sign out returns to sign in", sign_in_heading)
        page.goto(f"{ui.web}/dashboard")
        ui.sees(record, "and stays signed out", sign_in_heading)
        page.get_by_label("Email").fill("browser.user@example.com")
        page.get_by_label("Password").fill("the-wrong-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        ui.sees(record, "wrong password is explained", page.get_by_text("Wrong email or password."))
        ui.shot(record, "wrong-password")
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name="Sign in", exact=True).click()
        ui.sees(record, "right password signs in", heading)
        missing = page.goto(f"{ui.web}/no-such-page")
        record.equal("unknown address", missing.status, 404)
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        record.data["db_after"] = api.state()["tables"]["users"]


# --- languages and translation ----------------------------------------------

LANGUAGES = "languages-and-translation"
TRANSLATE_MOCKED = [*BACKEND_MOCKED, "Sarvam's translate endpoint (a stand-in)"]


def translations(api: Api) -> list[dict]:
    return api.state()["translations"]


def ask(api: Api, headers: dict, text: str = "Did you take your medicine?", target: str = "ta-IN"):
    body = {"text": text, "source_language": "en-IN", "target_language": target}
    return api.call("POST", "/api/translate", json=body, headers=headers)


def outcome(response: httpx.Response) -> tuple[int, str | None]:
    return response.status_code, response.json().get("detail")


def older_database_upgrade(run, api):
    with api.leg(run, "api-older-database-upgrade", LANGUAGES,
                 ["schema upgrade", *BACKEND_LIVE],
                 [*TRANSLATE_MOCKED, "the older database is made by removing what M2.4 to M3 added"]
                 ) as record:
        _start(api, record)
        parent = api.parent()
        call = api.seed("call_logs", parent_id=parent["id"], status="completed",
                        summary="Slept well.")
        api.control("older-database")
        api.control("restart")
        time.sleep(1)
        record.check("the server starts on the older database", api.wait_until_up())
        stored, user = api.rows("parents")[0], api.rows("users")[0]
        record.check("the columns were added", "language" in stored and "reading_language" in user,
                     sorted(stored))
        record.equal("an old parent gets the weekly goal of three", stored.get("weekly_call_goal"), 3)
        record.equal("the parent and the call are still there",
                     (stored["name"], api.rows("call_logs")[0]["summary"]), ("Asha", "Slept well."))
        auth = api.signed_in()
        listed = api.call("GET", "/api/parents", headers=auth).json()
        record.equal("an old parent is called in the server's language",
                     listed[0].get("language"), "hi-IN")
        changed = api.call("PUT", f"/api/parents/{parent['id']}", json={"language": "ta-IN"},
                           headers=auth)
        record.equal("the older database accepts a language",
                     (changed.status_code, changed.json().get("language")), (200, "ta-IN"))
        record.equal("reads in English until a language is chosen",
                     api.call("GET", "/api/user/profile", headers=auth).json().get("reading_language"),
                     "en-IN")
        note = api.call("POST", f"/api/parents/{parent['id']}/logs/{call['id']}/translation",
                        json={"language": "bn-IN"}, headers=auth)
        record.equal("an old call can be translated", note.status_code, 200)
        today = datetime.now(ZoneInfo(parent["timezone"])).date()
        talked = api.call("PUT", f"/api/parents/{parent['id']}/family-calls/{today}", headers=auth)
        record.equal("a call of the family's own can be counted",
                     (talked.status_code, len(api.rows("family_calls"))), (200, 1))
        asked = api.call("POST", f"/api/parents/{parent['id']}/questions", headers=auth,
                         json={"text": "Did the physio come?", "language": "en-IN"})
        record.equal("a question of the family's own can be kept",
                     (asked.status_code, len(api.rows("family_questions"))), (201, 1))
        sent = send_document(api, auth, parent)
        record.equal("a prescription can be added", (sent.status_code, len(api.rows("prescriptions"))),
                     (202, 1))
        record.data["db_after"] = api.snapshot()


def choose_languages(run, api):
    with api.leg(run, "api-languages", LANGUAGES, BACKEND_LIVE, BACKEND_MOCKED) as record:
        _start(api, record)
        auth = api.signed_in()
        record.data["db_before"] = api.snapshot()
        meera = new_parent("Meera", "+919999900002") | {"language": "ta-IN"}
        made = api.call("POST", "/api/parents", json=meera, headers=auth)
        record.equal("a parent is saved with their language",
                     (made.status_code, made.json().get("language")), (201, "ta-IN"))
        for code in ("en-IN", "fr-FR"):
            body = new_parent("Arun", "+919999900003") | {"language": code}
            record.equal(f"no calls in {code}",
                         api.call("POST", "/api/parents", json=body, headers=auth).status_code, 422)
        record.equal("refused ones saved nothing", len(api.rows("parents")), 1)
        path = f"/api/parents/{made.json()['id']}"
        changed = api.call("PUT", path, json={"language": "bn-IN"}, headers=auth)
        record.equal("the language can be changed", changed.json().get("language"), "bn-IN")
        record.equal("which is not a schedule change",
                     api.rows("parents")[0]["reschedule_count_this_week"], 0)

        profile = api.call("PATCH", "/api/user/profile", json={"reading_language": "kn-IN"},
                           headers=auth)
        record.equal("a reading language is saved",
                     (profile.status_code, profile.json().get("reading_language")), (200, "kn-IN"))
        record.equal("an unknown one is refused",
                     api.call("PATCH", "/api/user/profile", json={"reading_language": "xx-IN"},
                              headers=auth).status_code, 422)
        record.equal("and leaves the choice alone",
                     api.call("GET", "/api/user/profile", headers=auth).json()["reading_language"],
                     "kn-IN")

        api.register("other@example.com")
        other = api.signed_in("other@example.com")
        refused = api.call("PUT", path, json={"language": "od-IN"}, headers=other)
        record.equal("another account cannot change it",
                     (refused.status_code, api.rows("parents")[0]["language"]), (403, "bn-IN"))
        record.data["db_after"] = api.snapshot()


def translate(run, api):
    with api.leg(run, "api-translate", LANGUAGES, ["translation", *BACKEND_LIVE],
                 [*TRANSLATE_MOCKED, "the end of the voice session is started by the harness",
                  "the summary model is unreachable"]) as record:
        _start(api, record)
        auth = api.signed_in()
        record.equal("a sign-in is needed", ask(api, {}).status_code, 401)
        record.equal("without one nothing is sent", translations(api), [])

        done = ask(api, auth)
        record.equal("a sentence is translated",
                     (done.status_code, done.json().get("translated_text")),
                     (200, "தமிழ் · Did you take your medicine?"))
        sent = translations(api)[-1]
        record.equal("with Mayura, in everyday speech", (sent["model"], sent["mode"]),
                     ("mayura:v1", "modern-colloquial"))
        record.data["sarvam"]["request"] = sent

        parent = api.parent()
        call = api.seed("call_logs", parent_id=parent["id"], status="completed",
                        summary="Asha had poha.", extracted_data={"concerns": ["Knee pain"]})
        path = f"/api/parents/{parent['id']}/logs/{call['id']}/translation"
        before = len(translations(api))
        note = api.call("POST", path, json={"language": "bn-IN"}, headers=auth)
        record.equal("a note is translated", note.json().get("summary"), "বাংলা · Asha had poha.")
        again = api.call("POST", path, json={"language": "bn-IN"}, headers=auth)
        record.equal("and read the second time, not sent again",
                     (again.json(), len(translations(api)) - before), (note.json(), 2))
        api.call("PATCH", "/api/user/profile", json={"reading_language": "bn-IN"}, headers=auth)
        history = api.call("GET", f"/api/parents/{parent['id']}/logs", headers=auth).json()
        record.equal("the history carries it", history[0].get("translation"), note.json())

        live = api.seed("call_logs", parent_id=parent["id"], status="in-progress")
        said = "Assistant: Namaste\nUser: haan maine nashta kar liya hai"
        api.control("finalize", {"call_id": live["id"], "parent": parent, "transcript": said})
        deadline = time.time() + 30
        while not (made := [r for r in api.rows("call_translations")
                            if r["call_log_id"] == live["id"]]) and time.time() < deadline:
            time.sleep(0.5)
        record.check("a finished call is translated for the family", bool(made),
                     made and made[0]["summary"])

        api.register("other@example.com")
        other = api.signed_in("other@example.com")
        theirs = api.call("POST", "/api/parents", json=new_parent("Devi", "+919999900004"),
                          headers=other).json()
        their_call = api.seed("call_logs", parent_id=theirs["id"], status="completed",
                              summary="A private note.")
        before = len(translations(api))
        sneaky = api.call("POST", f"/api/parents/{parent['id']}/logs/{their_call['id']}/translation",
                          json={"language": "ta-IN"}, headers=auth)
        record.equal("another family's call is not found through one's own parent",
                     sneaky.status_code, 404)
        record.equal("another account cannot translate this one",
                     api.call("POST", path, json={"language": "ta-IN"}, headers=other).status_code, 403)
        record.equal("neither sends anything", len(translations(api)), before)

        used = sum(row["characters"] for row in api.rows("translation_usage")
                   if row["user_id"] == USER_ID)
        api.control("settings", {"MAX_DAILY_TRANSLATED_CHARS_PER_USER": used + 5})
        over = ask(api, auth, "Sleep well")
        record.equal("over the daily allowance is refused", over.status_code, 429)
        record.equal("and not sent", len(translations(api)), before)
        record.equal("a saved note stays free",
                     api.call("POST", path, json={"language": "bn-IN"}, headers=auth).status_code, 200)
        api.control("settings", {"MAX_DAILY_TRANSLATED_CHARS_PER_USER": 20000})

        for status, message in ((500, "Translation is busy. Please try again in a minute."),
                                (403, "Translation is not available right now.")):
            api.control("sarvam-status", {"status": status})
            record.equal(f"Sarvam answering {status} is explained", outcome(ask(api, auth)),
                         (503, message))
        api.control("sarvam-status", {"status": 200})
        api.control("settings", {"SARVAM_API_KEY": None})
        before = len(translations(api))
        record.equal("without a key the reason is given", outcome(ask(api, auth)),
                     (503, "Translation is not set up on this server."))
        record.equal("and nothing is sent", len(translations(api)), before)
        record.data["db_after"] = api.snapshot()


SENTENCE = "नमस्ते, आप कैसे हैं?"


def speech_and_letters(run, api):
    """A first sentence, heard and written in English letters: counted, and never stored."""
    with api.leg(run, "api-speech", LANGUAGES,
                 [*BACKEND_LIVE, "the Bulbul client over a real socket", "the daily allowance"],
                 [*BACKEND_MOCKED, "Sarvam's Bulbul and Transliterate endpoints (stand-ins)"]) as record:
        _start(api, record)
        auth = api.signed_in()

        def post(path: str, text: str = SENTENCE, language: str = "hi-IN", headers=None) -> httpx.Response:
            return api.call("POST", f"/api/{path}", json={"text": text, "language": language},
                            headers=auth if headers is None else headers)

        said = lambda: api.state()["speeches"]
        written = lambda: api.state()["transliterations"]
        counted = lambda: sum(row["characters"] for row in api.rows("translation_usage"))
        heard = post("speech")
        record.check("a sentence comes back as sound",
                     heard.status_code == 200 and heard.content[:4] == b"RIFF" and len(heard.content) > 1000,
                     [heard.status_code, len(heard.content)])
        record.equal("which is not to be kept", heard.headers.get("cache-control"), "private, no-store")
        record.equal("its characters are counted", counted(), len(SENTENCE))
        post("speech", "வணக்கம்", "ta-IN")
        asked = [(one["text"], one["language_code"]) for one in said()]
        record.equal("Bulbul is asked for the words, in their language", asked,
                     [(SENTENCE, "hi-IN"), ("வணக்கம்", "ta-IN")])
        voices = [one["speaker"] for one in said()]
        record.check("in the voice that calls them in that language", all(voices) and voices[0] != voices[1], voices)

        before = counted()
        letters = post("transliterate")
        record.equal("the same words come back in English letters", letters.json(), {"text": "romanised hi-IN"})
        record.equal("those are counted too", counted(), before + len(SENTENCE))
        files = api.state()["files"]
        record.check("nothing said or written is stored",
                     bool(files) and not any(SENTENCE.encode() in Path(f).read_bytes() for f in files), len(files))

        asked_so_far = (len(said()), len(written()))
        record.equal("a long text is not spoken", post("speech", "क" * 301).status_code, 422)
        record.equal("English is not a language they are called in", post("speech", "Hello", "en-IN").status_code, 422)
        record.equal("nobody signed out can ask",
                     [post(path, headers={}).status_code for path in ("speech", "transliterate")], [401, 401])
        api.control("settings", {"MAX_DAILY_TRANSLATED_CHARS_PER_USER": counted()})
        record.equal("over the day's allowance both are refused",
                     [post(path).status_code for path in ("speech", "transliterate")], [429, 429])
        api.control("settings", {"MAX_DAILY_TRANSLATED_CHARS_PER_USER": 20000, "SARVAM_API_KEY": ""})
        record.equal("without a key both say so",
                     [post(path).status_code for path in ("speech", "transliterate")], [503, 503])
        api.control("settings", {"SARVAM_API_KEY": "verify-sarvam-key"})
        record.equal("and Sarvam was asked for none of these", (len(said()), len(written())), asked_so_far)
        api.control("failing", {"speech": True, "letters": 500})
        failed = [post(path) for path in ("speech", "transliterate")]
        record.equal("a failure at Sarvam is told plainly",
                     [(r.status_code, bool(r.json().get("detail"))) for r in failed], [(503, True)] * 2)
        record.data["db_after"] = api.snapshot()


def languages_in_the_browser(run, api, ui):
    with leg(run, "ui-languages-and-translate", LANGUAGES, UI_LIVE,
             [*UI_MOCKED, "Sarvam's translate, transliterate and Bulbul endpoints (stand-ins)"]) as record:
        _start(api, record)
        ui.fresh()
        ui.dashboard()
        page = ui.page
        page.get_by_role("button", name="Add parent").first.click()
        dialog = page.get_by_role("dialog", name="Add a parent")
        dialog.get_by_label("Their name").fill("Meera")
        dialog.get_by_label("Your name, as they know you").fill("Ravi")
        dialog.get_by_label("Their phone number").fill("+919999900002")
        dialog.get_by_label("Language they speak").select_option("ta-IN")
        dialog.get_by_role("checkbox", name=re.compile("I have asked them")).check()
        dialog.get_by_role("button", name="Add parent").click()
        ui.sees(record, "their language is shown", page.get_by_text("Calls in Tamil").first)
        record.equal("and stored", [row["language"] for row in api.rows("parents")], ["ta-IN"])

        card = page.get_by_role("form", name="Say it in their language")
        record.equal("the card offers their language",
                     card.get_by_label("To", exact=True).input_value(), "ta-IN")
        words = card.get_by_label("What do you want to say?")
        words.fill("Did you eat?")
        words.press("Tab")
        page.keyboard.press("Enter")  # the Translate button, by keyboard
        result = card.locator('p[lang="ta-IN"]')
        ui.sees(record, "a sentence is translated, marked as Tamil", result)
        ui.sees(record, "and written in English letters", card.locator('p[lang="ta-Latn"]'))
        ui.sees(record, "and says a machine translated it", card.get_by_text("Machine translated."))
        card.get_by_role("button", name="Hear it").click()
        heard = "() => { const a = document.querySelector('audio[aria-label=\\'Hear it\\']'); return !!a && a.duration > 0 }"
        try:
            page.wait_for_function(heard, timeout=10_000)
            said = api.state()["speeches"][-1]
            record.equal("and can be heard, as Bulbul says it in Tamil",
                         (said["language_code"], said["text"] == result.first.inner_text()), ("ta-IN", True))
        except Exception as error:
            record.check("and can be heard, as Bulbul says it in Tamil", False, type(error).__name__)
        ui.shot(record, "translate-card")
        api.control("failing", {"letters": 500})
        words.fill("Sleep well")
        card.get_by_role("button", name="Translate").click()
        ui.sees(record, "without English letters the sentence is still shown",
                result.filter(has_text="Sleep well"))
        record.equal("and that line is left out", card.locator('p[lang="ta-Latn"]').count(), 0)
        api.control("failing", {"letters": "slow"})
        words.fill("Come soon")
        card.get_by_role("button", name="Translate").click()
        try:  # well within the wait for the letters
            result.filter(has_text="Come soon").wait_for(timeout=5_000)
            record.equal("the translation is shown before its English letters",
                         (card.get_by_role("button", name="Hear it").count(), card.locator('p[lang="ta-Latn"]').count()),
                         (1, 0))
        except Exception as error:
            record.check("the translation is shown before its English letters", False, type(error).__name__)
        ui.sees(record, "which arrive under it", card.locator('p[lang="ta-Latn"]'))
        api.control("failing", {"letters": 200})

        page.goto(f"{ui.web}/dashboard/settings")
        page.get_by_label("Read check-ins in").select_option("bn-IN")
        page.get_by_role("button", name="Save profile").click()
        ui.sees(record, "the reading language is saved", page.get_by_text("Profile saved."))
        parent = api.rows("parents")[0]
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(hours=2),
                 summary="Meera had breakfast and slept well.",
                 transcript="Assistant: எப்படி இருக்கீங்க?\nUser: முழங்கால் வலிக்குது.",
                 extracted_data={"concerns": ["Knee pain"], "vitality_score": 90,
                                 "evidence": [{"concern": "Knee pain", "line": 1}]})
        page.goto(f"{ui.web}/dashboard")
        region = ui.open_parent("Meera")
        region.get_by_role("button", name="Translate into Bengali").click()
        ui.sees(record, "the note is read in Bengali",
                region.locator('p[lang="bn-IN"]').filter(has_text="Meera had breakfast"))
        ui.sees(record, "marked as machine translated",
                region.get_by_text("Machine translated into Bengali."))
        their_card = page.locator("article").filter(
            has=page.get_by_role("button", name=re.compile(r"^Meera\s*,? view details")))
        ui.sees(record, "the parent's card shows the same words", their_card.locator('p[lang="bn-IN"]'))
        ui.shot(record, "note-in-bengali")
        theirs = region.locator("figure").filter(has=page.locator("blockquote"))
        ui.sees(record, "what they said is quoted under the worry", theirs.filter(has_text="முழங்கால்"))
        record.equal("their words can be read, and never given a voice",
                     (theirs.count() > 0, theirs.get_by_role("button", name="Hear it").count()), (True, 0))
        quoted = region.locator("div.border-l-4").filter(has=page.locator("blockquote")).first
        letters = quoted.get_by_role("button", name="Show in English letters")
        api.control("failing", {"letters": 503})
        if letters.count():
            letters.click()
        ui.sees(record, "a refusal of their English letters is told",
                quoted.get_by_role("alert").filter(has_text="Latin letters are not available"))
        api.control("failing", {"letters": 200})
        record.equal("and can be tapped again", letters.count(), 1)
        if letters.count():
            letters.click()
        ui.sees(record, "their words in English letters, when asked for", quoted.locator('p[lang="ta-Latn"]'))
        region.get_by_role("button", name="Show original").click()
        record.equal("the original is one click away",
                     (region.locator('p[lang="bn-IN"]').count(),
                      region.get_by_text("Meera had breakfast and slept well.", exact=True).count() > 0),
                     (0, True))
        region.get_by_text("Read in…").click()
        region.get_by_label("Language", exact=True).select_option("od-IN")
        region.get_by_role("button", name="Translate", exact=True).click()
        ui.sees(record, "any call can be read in another language, marked for screen readers",
                region.locator('p[lang="or-IN"]'))

        newer = api.seed("call_logs", parent_id=parent["id"], status="completed",
                         created_at=ago(minutes=5), summary="Meera walked in the garden.",
                         extracted_data={"vitality_score": 100})
        page.goto(f"{ui.web}/dashboard")
        region = ui.open_parent("Meera")
        ui.sees(record, "a note not yet translated is shown as written",
                region.get_by_text("Meera walked in the garden.", exact=True))
        # What the server does a few seconds after it marks a call completed.
        api.seed("call_translations", call_log_id=newer["id"], language="bn-IN",
                 summary="মীরা বাগানে হাঁটলেন।", concerns=[])
        arrived = 'p[lang="bn-IN"]'
        ui.sees(record, 'a translation that arrives after "completed" is shown without a reload',
                region.locator(arrived).filter(has_text="মীরা বাগানে"))
        ui.sees(record, "on the card too", their_card.locator(arrived).filter(has_text="মীরা বাগানে"))

        api.control("sarvam-status", {"status": 500})
        words.fill("Sleep well")
        card.get_by_role("button", name="Translate").click()
        ui.sees(record, "a failure is explained", card.get_by_role("alert"))
        record.check("with another try offered",
                     card.get_by_role("button", name="Try again").is_visible())
        ui.shot(record, "translate-failed")

        page.set_viewport_size({"width": 360, "height": 780})
        record.check("fits a phone without sideways scrolling",
                     page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        ui.shot(record, "phone")
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        record.data["db_after"] = api.snapshot()


PRESCRIPTIONS, DEMO = "prescriptions-and-reminders", "judge-demo"
DOCUMENTS_MOCKED = ["Sarvam Document AI (a stand-in that always reads the same page)",
                    "Sarvam's chat API (a stand-in that refuses a request off the published spec)",
                    *BACKEND_MOCKED]
PAGE_MARK = b"the-page-itself"
PNG = b"\x89PNG\r\n\x1a\n" + PAGE_MARK
METFORMIN = {"name": "Metformin", "strength": "500 mg", "slots": ["after_dinner"], "days": 30}


def pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def documents_url(parent: dict, rest: str = "") -> str:
    return f"/api/parents/{parent['id']}/prescriptions{rest}"


def settled(api: Api, path: str, headers: dict, seconds: float = 15) -> dict:
    """The document once it is no longer being read, asked for as the dashboard asks."""
    deadline = time.monotonic() + seconds
    while (document := api.call("GET", path, headers=headers).json())["status"] == "reading":
        if time.monotonic() > deadline:
            break
        time.sleep(0.25)
    return document


def send_document(api: Api, headers: dict, parent: dict, page: bytes = PNG) -> httpx.Response:
    return api.call("POST", documents_url(parent, "?kind=prescription"), content=page, headers=headers)


def prescriptions(run, api):
    with api.leg(run, "api-prescriptions", PRESCRIPTIONS, ["prescriptions", *BACKEND_LIVE],
                 DOCUMENTS_MOCKED) as record:
        _start(api, record)
        parent, auth = api.parent(), api.signed_in()
        sent = lambda: len(api.state()["documents"])
        record.equal("a sign-in is needed", send_document(api, {}, parent).status_code, 401)
        for what, page, status in (("a text file", b"hello", 415), ("a locked or damaged PDF", b"%PDF-1", 422),
                                   ("six pages", pdf(6), 422), ("over 10 MB", PNG + bytes(10 * 2**20), 413)):
            record.equal(f"{what} is refused", send_document(api, auth, parent, page).status_code, status)
        record.equal("and none of them was sent", sent(), 0)

        api.control("lose", {"table": "prescriptions", "op": "upsert"})
        made = send_document(api, auth, parent)
        record.equal("a page is sent, though the database's answer was lost",
                     (made.status_code, made.json().get("status"), len(api.rows("prescriptions"))),
                     (202, "reading", 1))
        path = documents_url(parent, f"/{made.json()['id']}")
        record.equal("still being read", api.call("GET", path, headers=auth).json()["status"], "reading")
        draft = settled(api, path, auth)
        record.equal("then ready to check", draft["status"], "review")
        first, second, third = draft["draft"]["medicines"]
        record.equal("1-0-1 after food is worked out", first["slots"], ["after_breakfast", "after_dinner"])
        record.equal("an unsure name is marked", (first["unsure"], second["unsure"]), ([], ["name"]))
        record.equal("a medicine for when it is needed has no time", (third["slots"], third["timing_note"]),
                     ([], "as_needed"))
        record.equal("nothing is a reminder yet", api.rows("care_reminders"), [])
        record.equal("our own name for the file went to Sarvam",
                     [d["file_name"] for d in api.state()["documents"]], ["document.png"])

        body = {"medicines": [METFORMIN], "follow_up": {"date": "2099-01-04", "note": "Sugar report"}}
        wrong = {"medicines": [METFORMIN | {"slots": ["at_noon"]}]}
        record.equal("a time that does not exist is refused",
                     api.call("PUT", f"{path}/confirm", json=wrong, headers=auth).status_code, 422)
        done = api.call("PUT", f"{path}/confirm", json=body, headers=auth)
        record.equal("what the family confirmed is saved, and only that",
                     (done.json().get("status"), sorted(r["title"] for r in api.rows("care_reminders"))),
                     ("confirmed", ["Metformin", "Sugar report"]))
        listed = api.call("GET", "/api/parents", headers=auth).json()[0]
        record.equal("a confirmed medicine counts, though nobody ticked the box",
                     (listed["medicines_confirmed"], listed["takes_medications"]), (True, False))
        files = api.state()["files"]
        if files:
            record.check("the page itself is not stored",
                         not any(PAGE_MARK in Path(file).read_bytes() for file in files))

        api.register("other@example.com")
        other = api.signed_in("other@example.com")
        theirs = api.call("POST", "/api/parents", json=new_parent("Devi", "+919999900004"), headers=other).json()
        record.equal("another account cannot add to this parent",
                     send_document(api, other, parent).status_code, 403)
        sneaky = documents_url(theirs, f"/{made.json()['id']}")
        record.equal("another family's prescription is not found through one's own parent",
                     [api.call("GET", sneaky, headers=other).status_code,
                      api.call("PUT", f"{sneaky}/confirm", json=body, headers=other).status_code,
                      api.call("DELETE", sneaky, headers=other).status_code], [404] * 3)

        used = lambda: sum(r["pages"] for r in api.rows("document_usage") if r["user_id"] == USER_ID)
        before = (used(), sent())
        api.control("document-answer", {"status": 500})
        record.equal("Sarvam failing is explained", outcome(send_document(api, auth, parent)),
                     (503, "Reading documents is busy. Please try again in a minute."))
        record.equal("and costs nothing of the day's allowance", (used(), sent()), before)
        api.control("document-answer", {"status": 200, "job": "failed"})
        bad = documents_url(parent, f"/{send_document(api, auth, parent).json()['id']}")
        record.equal("a page that cannot be read ends as failed", settled(api, bad, auth)["status"], "failed")
        before = sent()
        api.control("settings", {"MAX_DAILY_DOCUMENT_PAGES_PER_USER": used() + 1})
        record.equal("over the daily pages is refused",
                     send_document(api, auth, parent, pdf(2)).status_code, 429)
        record.equal("and not sent", sent(), before)

        gone = api.call("DELETE", path, headers=auth).status_code
        record.equal("removing it takes its reminders along", (gone, api.rows("care_reminders")), (204, []))
        record.data["db_after"] = api.snapshot()


def prescription_in_the_browser(run, api, ui):
    with leg(run, "ui-prescription", PRESCRIPTIONS, UI_LIVE,
             ["Cloudflare Pages routing (a local static server)", *DOCUMENTS_MOCKED]) as record:
        _start(api, record)
        ui.fresh()
        parent = api.parent()
        # A day with no medicine score, so that only what is confirmed can bring the chart.
        api.seed("parent_daily_metrics", parent_id=parent["id"], date=ago()[:10], mood_score=4)
        ui.dashboard()
        page, region = ui.page, ui.open_parent("Asha")
        region.get_by_role("button", name="Trends", exact=True).click()
        region.get_by_role("heading", name="Meals", exact=True).wait_for()
        record.equal("no medicines chart before anything is confirmed",
                     region.get_by_role("heading", name="Medicines", exact=True).count(), 0)
        region.get_by_role("button", name="Medicines", exact=True).click()
        form = region.get_by_role("form", name="Read a document")
        ui.sees(record, "says where the page goes, and for how long", form.get_by_text("up to 45 days"))
        record.check("before the file is chosen", page.evaluate("""() => {
            const form = document.querySelector('form[aria-label="Read a document"]');
            const notice = [...form.querySelectorAll('p')].find((p) => p.textContent.includes('45 days'));
            return !!(notice.compareDocumentPosition(form.querySelector('input[type=file]')) & 4);
        }"""))
        photo = form.get_by_label("Photo or PDF")
        photo.set_input_files({"name": "holiday.txt", "mimeType": "text/plain", "buffer": b"hello"})
        ui.sees(record, "the wrong kind of file is refused at once", form.get_by_text("Please choose a PDF"))
        read = form.get_by_role("button", name="Read it")
        record.check("and cannot be sent", read.is_disabled())
        photo.set_input_files({"name": "asha-prescription.png", "mimeType": "image/png", "buffer": PNG})
        read.focus()
        page.keyboard.press("Enter")
        ui.sees(record, "says that it is reading", region.get_by_text("Reading the page."))
        ui.shot(record, "prescription-reading")
        check = region.get_by_role("form", name="Check what was read")
        ui.sees(record, "then shows what was read", check)
        record.equal("the file's own name stayed in the browser",
                     [d["file_name"] for d in api.state()["documents"]], ["document.png"])
        second = check.get_by_role("group", name="Medicine 2", exact=True)
        ui.sees(record, "an unsure name asks for a second look", second.get_by_text("Look at the paper again"))
        ui.shot(record, "prescription-review")
        record.equal("nothing is saved before it is confirmed", api.rows("care_reminders"), [])

        second.get_by_label("Name").fill("Amlodipine")
        first = check.get_by_role("group", name="Medicine 1", exact=True)
        morning = first.get_by_role("checkbox", name="After breakfast")
        morning.focus()
        page.keyboard.press("Space")  # taken off, by keyboard
        check.get_by_role("button", name="Remove Paracetamol").click()
        confirm = check.get_by_role("button", name="This is right, confirm")
        confirm.focus()
        page.keyboard.press("Enter")
        ui.sees(record, "says what happens next", region.get_by_text("The next calls will ask Asha about this."))
        ui.sees(record, "dates are written out", region.get_by_text("On 4 January 2099"))
        record.equal("the corrected list is what was saved",
                     [(r["title"], r["slots"]) for r in api.rows("care_reminders") if r["kind"] == "medicine"],
                     [("Metformin", ["after_dinner"]), ("Amlodipine", ["after_breakfast"])])
        ui.shot(record, "prescription-confirmed")
        region.get_by_role("button", name="Trends", exact=True).click()
        ui.sees(record, "confirming brings the medicines chart, without a reload",
                region.get_by_role("heading", name="Medicines", exact=True))
        region.get_by_role("button", name="Medicines", exact=True).click()

        region.get_by_role("button", name="Change").click()
        check.get_by_role("button", name="Remove Metformin").click()
        confirm.click()
        region.get_by_role("button", name="Change").wait_for()  # the list is back
        record.equal("it can be changed later", [r["title"] for r in api.rows("care_reminders")
                                                 if r["kind"] == "medicine"], ["Amlodipine"])

        api.control("document-answer", {"status": 500})
        photo.set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": PNG})
        read.click()
        ui.sees(record, "a failure is explained", form.get_by_role("alert").get_by_text("busy"))
        record.check("with another try offered", form.get_by_role("button", name="Try again").is_visible())
        api.control("document-answer", {"status": 200, "job": "failed"})
        form.get_by_role("button", name="Try again").click()
        ui.sees(record, "a page nobody can read says what to try", region.get_by_text("Try a sharper, straight photo"))
        page.set_viewport_size({"width": 360, "height": 780})
        record.check("fits a phone without sideways scrolling",
                     page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        ui.shot(record, "prescription-phone")

        region.get_by_role("article", name="Prescription").last.get_by_role("button", name="Remove").click()
        page.get_by_role("dialog").get_by_role("button", name="Remove").click()
        page.get_by_role("dialog").wait_for(state="detached")
        record.equal("removing it takes its reminders along", api.rows("care_reminders"), [])

        api.control("document-answer", {"status": 200, "job": "completed"})
        form.get_by_label("What is it?").select_option("lab_report")
        photo.set_input_files({"name": "report.png", "mimeType": "image/png", "buffer": PNG})
        read.click()
        check.get_by_label("Date").fill("")  # no next visit to remind about
        check.get_by_role("button", name="Keep this report").click()
        ui.sees(record, "a lab report is kept with nothing to remind about",
                region.get_by_text("Kept. There is nothing to remind about."))
        record.equal("and it makes no reminder",
                     ([r["status"] for r in api.rows("prescriptions") if r["kind"] == "lab_report"],
                      api.rows("care_reminders")), (["confirmed"], []))
        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        record.data["db_after"] = api.snapshot()


MORE_THINGS = "Four more things, 20 seconds each"
# As Document AI reads the stand-in's page.
AS_READ = [
    {"name": "Metformin", "strength": "500 mg", "frequency": "1-0-1", "food": "After food", "duration": "30 days"},
    {"name": "Amlodipin", "strength": "5 mg", "frequency": "OD", "food": "After food", "duration": "30 days"},
    {"name": "Paracetamol", "strength": "650 mg", "frequency": "SOS", "food": "After food", "duration": "5 days"},
]
INVENTED = [{"name": name, "strength": "10 mg", "frequency": "1-0-1", "food": "", "duration": "30 days"}
            for name in ("Telma", "Zofran", "Ecosprin", "Augmentin", "Clopilet", "Losartan",
                         "Ramipril", "Gliclazide", "Levocet", "Montair")]


def _second_disagrees() -> list[dict]:
    """A strength read ten times over, a line not seen, and a line of its own."""
    return [AS_READ[0], AS_READ[1] | {"strength": "50 mg"}, INVENTED[0]]


def second_reader(run, api):
    with api.leg(run, "api-second-reader", PRESCRIPTIONS,
                 ["second_reader", "comparison", "prescriptions", *BACKEND_LIVE], DOCUMENTS_MOCKED) as record:
        _start(api, record)
        parent, auth = api.parent(), api.signed_in()
        # This leg reads more pages than a day allows.
        api.control("settings", {"MAX_DAILY_DOCUMENT_PAGES_PER_USER": 100})
        sent = lambda: len(api.state()["second_reads"])

        def read(page: bytes = PNG, kind: str = "prescription") -> tuple[str, dict]:
            made = api.call("POST", documents_url(parent, f"?kind={kind}"), content=page, headers=auth)
            path = documents_url(parent, f"/{made.json()['id']}")
            return path, settled(api, path, auth).get("draft") or {}

        def checks(draft: dict) -> list:
            return [row.get("check") for row in draft.get("medicines", [])]

        def confirm(path: str, medicines: list, answers: list | None = None) -> httpx.Response:
            body = {"medicines": medicines, "follow_up": None, "answers": answers or []}
            return api.call("PUT", f"{path}/confirm", json=body, headers=auth)

        path, draft = read()
        record.equal("where both read the same, each line says so", checks(draft), ["same"] * 3)
        record.equal("and who read the page a second time", draft.get("second"),
                     {"by": "gemma4", "why_not": None, "also": []})
        asked = api.state()["second_reads"][-1]
        record.equal("the request is one the published API takes", asked["wrong"], [])
        told = json.dumps(asked["request"])
        record.equal("it is not told what the first read",
                     [word for word in ("Metformin", "Amlodipin", "Paracetamol", "650 mg") if word in told], [])
        record.equal("the photo itself is what it gets",
                     base64.b64decode(asked["picture"].partition(",")[2]), PNG)

        api.control("second-answer", {"rows": AS_READ + INVENTED})
        path, draft = read()
        record.equal("the second reader adds no row", [row["name"] for row in draft["medicines"]],
                     [row["name"] for row in AS_READ])
        record.equal("what only it saw is named, and no more", draft["second"]["also"],
                     [row["name"] for row in INVENTED])
        kept = [METFORMIN]
        record.equal("ten invented lines make no reminder",
                     (confirm(path, kept).status_code, [r["title"] for r in api.rows("care_reminders")]),
                     (200, ["Metformin"]))
        api.call("DELETE", path, headers=auth)

        api.control("second-answer", {"rows": _second_disagrees()})
        path, draft = read()
        first, second, third = draft["medicines"]
        record.equal("a difference is left to the family",
                     (second["check"], second["differs"], second["strength"], second["other"]["strength"]),
                     ("differ", ["strength"], "5 mg", "50 mg"))
        record.equal("a line only one reader saw is marked", third["check"], "only_first")
        closed = confirm(path, kept)
        record.equal("nothing is confirmed while a difference is open",
                     (closed.status_code, closed.json().get("detail"), api.rows("care_reminders")),
                     (422, "The two readers differ on Amlodipin. Choose a reading, or type it.", []))
        half = confirm(path, kept, [{"row": 1, "choice": "first"}])
        record.equal("nor while a line one reader saw is not checked", half.status_code, 422)
        record.equal("an answer that does not fit the line is no answer",
                     [confirm(path, kept, [{"row": 1, "choice": "checked"}, {"row": 2, "choice": "checked"}]).status_code,
                      confirm(path, kept, [{"row": 1, "choice": "first"}, {"row": 2, "choice": "first"}]).status_code],
                     [422, 422])
        done = confirm(path, kept, [{"row": 1, "choice": "second"}, {"row": 2, "choice": "removed"}])
        record.equal("answered, it is confirmed as the family sent it",
                     (done.status_code, [r["title"] for r in api.rows("care_reminders")]), (200, ["Metformin"]))
        api.call("DELETE", path, headers=auth)

        six = AS_READ[0] | {"name": "Vitamin B6"}
        api.control("document-answer", {"read": [six]})
        api.control("second-answer", {"rows": [six | {"name": "Vitamin B12"}]})
        path, draft = read()
        record.equal("B6 is never paired with B12",
                     (checks(draft), draft["second"]["also"]), (["only_first"], ["Vitamin B12"]))
        line = lambda name, strength, frequency: {"name": name, "strength": strength, "frequency": frequency,
                                                  "food": "", "duration": "30 days"}
        api.control("document-answer", {"read": [
            line("Metformin", "500 mg", "१-०-१"), line("Mixtard", "", "10 units before breakfast"),
            line("Thyronorm", "25 mcg", "1-0-0"), line("Atorva", "10 mg", "1-2 tabs at night")]})
        api.control("second-answer", {"rows": [
            line("Metformin", "500mg", "1-0-1"), line("Mixtard", "", "40 units before breakfast"),
            line("Thyronorm", "25 mgm", "1-0-0"), line("Atorva", "10 mg", "1 tab at night")]})
        path, draft = read()
        record.equal("a dose written in Hindi digits has its nil dose at no time",
                     draft["medicines"][0]["slots"], ["after_breakfast", "after_dinner"])
        record.equal("two readings that differ in how much or how strong are shown apart",
                     [(row["check"], row.get("differs")) for row in draft["medicines"][:3]],
                     [("same", None), ("differ", ["times"]), ("differ", ["strength"])])
        record.equal("words the rules cannot read are not agreement",
                     draft["medicines"][3].get("differs"), ["times"])
        api.control("document-answer", {"read": None})
        api.control("second-answer", {"rows": None})

        note = Image.Exif()
        note[ExifTags.Base.Orientation] = 6  # as a phone held upright saves it: on its side
        photo = io.BytesIO()
        Image.new("RGB", (60, 40), "white").save(photo, "JPEG", exif=note)
        read(photo.getvalue())
        with Image.open(io.BytesIO(base64.b64decode(api.state()["second_reads"][-1]["picture"]
                                                    .partition(",")[2]))) as shown:
            record.equal("a sideways photo is turned upright for the second reader", shown.size, (40, 60))

        before = sent()
        path, draft = read(pdf(1))
        record.equal("a PDF is read once, and says so",
                     (checks(draft), draft["second"]["why_not"], sent() - before), ([None] * 3, "pdf", 0))
        record.equal("and nothing waits for an answer", confirm(path, kept).status_code, 200)
        api.call("DELETE", path, headers=auth)

        for what, answer, why in (("a refusal", {"status": 500}, "failed"),
                                  ("an answer cut short", {"finish": "length"}, "failed"),
                                  ("a late answer", {"delay": 4}, "late")):
            api.control("second-answer", {"status": 200, "finish": "stop", "delay": 0, **answer})
            before = sent()
            path, draft = read()
            record.equal(f"{what} leaves the first reading, says why, and is not tried again",
                         (checks(draft), draft["second"]["why_not"], sent() - before), ([None] * 3, why, 1))
        api.control("second-answer", {"status": 200, "finish": "stop", "delay": 0})

        before = sent()
        _, draft = read(kind="lab_report")
        record.equal("a lab report is read once, and not sent twice", ("second" in draft, sent()), (False, before))
        api.control("settings", {"SECOND_READER": False})
        _, draft = read()
        record.equal("switched off, nothing is sent", ("second" in draft, sent()), (False, before))

        api.control("settings", {"SECOND_READER": True})
        api.control("document-answer", {"status": 500})
        used = lambda: sum(r["pages"] for r in api.rows("document_usage"))
        spent, before = used(), sent()
        refused = send_document(api, auth, parent)
        record.equal("a page Document AI refuses is not counted, and not sent to the second reader",
                     (refused.status_code, used(), sent()), (503, spent, before))
        files = api.state()["files"]
        if files:
            stored = b"".join(Path(file).read_bytes() for file in files)
            record.check("neither the page nor a copy of it is stored",
                         PAGE_MARK not in stored and base64.b64encode(PNG) not in stored)

        api.control("document-answer", {"status": 200})

        def upload_to_a_slow_second_reader() -> tuple[str, dict, float]:
            api.control("second-answer", {"delay": 2.5})
            started = time.monotonic()
            made = send_document(api, auth, parent)
            took = time.monotonic() - started
            row = next(r for r in api.rows("prescriptions") if r["id"] == made.json()["id"])
            return documents_url(parent, f"/{made.json()['id']}"), row, took

        path, row, took = upload_to_a_slow_second_reader()
        record.equal("the upload is answered, and the page saved, while the second reader is still at work",
                     (took < 1.5, row["status"], "waiting" in json.dumps(row["second_reading"])),
                     (True, "reading", True))
        # Asked twice: the first time a job is asked about, Document AI itself is still at work.
        waiting = [api.call("GET", path, headers=auth).json() for _ in range(2)]
        record.equal("the form waits for the second reader",
                     [(answer["status"], answer["draft"]) for answer in waiting], [("reading", None)] * 2)
        record.equal("and what it then saw is kept", checks(settled(api, path, auth)["draft"]), ["same"] * 3)

        path, row, _ = upload_to_a_slow_second_reader()
        api.control("restart")
        time.sleep(1)
        record.check("the server comes back", api.wait_until_up())
        record.equal("a restart in those seconds loses no page",
                     api.call("GET", path, headers=auth).json().get("status"), "reading")
        after = settled(api, path, auth)
        record.equal("and leaves one reading, which can be confirmed",
                     (after["status"], ((after.get("draft") or {}).get("second") or {}).get("why_not"),
                      confirm(path, kept).status_code), ("review", "late", 200))
        record.data["db_after"] = api.snapshot()


def two_readers_in_the_browser(run, api, ui):
    with leg(run, "ui-two-readers", PRESCRIPTIONS, UI_LIVE,
             ["Cloudflare Pages routing (a local static server)", *DOCUMENTS_MOCKED]) as record:
        _start(api, record)
        ui.fresh()
        api.parent()
        api.control("second-answer", {"rows": _second_disagrees()})
        ui.dashboard()
        page, region = ui.page, ui.open_parent("Asha")
        region.get_by_role("button", name="Medicines", exact=True).click()
        form = region.get_by_role("form", name="Read a document")
        ui.sees(record, "says that a photo is read twice, before it is chosen", form.get_by_text("read twice"))
        ui.sees(record, "and that nobody knows how long the second copy is kept",
                form.get_by_text("we do not know how long Sarvam keeps that copy"))
        photo = form.get_by_label("Photo or PDF")
        photo.set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": PNG})
        form.get_by_role("button", name="Read it").click()
        check = region.get_by_role("form", name="Check what was read")
        ui.sees(record, "names both readers", check.get_by_text("by Sarvam Document AI and by Gemma 4"))
        ui.sees(record, "what only the second saw is a sentence",
                check.get_by_text("Gemma 4 also read a line as"))
        medicine = lambda number: check.get_by_role("group", name=f"Medicine {number}", exact=True)
        record.equal("and not a line of the form", check.get_by_role("group", name="Medicine 4").count(), 0)
        ui.sees(record, "agreement is said plainly", medicine(1).get_by_text("Two readers read the same."))
        record.equal("never that it is correct", check.get_by_text(re.compile(r"\bcorrect\b", re.I)).count(), 0)
        second = medicine(2)
        ours, theirs = second.get_by_role("radio", name=re.compile("Document AI")), second.get_by_role(
            "radio", name=re.compile("Gemma 4"))
        ui.sees(record, "a difference stands side by side", second.get_by_text("differ on the strength"))
        record.equal("with nothing chosen",
                     page.evaluate("document.querySelectorAll('input[type=radio]:checked').length"), 0)
        record.equal("and no value filled in for it yet", second.get_by_label("Name").count(), 0)
        confirm = check.get_by_role("button", name="This is right, confirm")
        record.check("confirm is off until it is answered", confirm.is_disabled())
        ui.sees(record, "and says what is left to do", check.get_by_text("Choose a reading for Amlodipin."))
        ui.shot(record, "two-readers-open")

        theirs.check()
        record.equal("choosing the other reading fills it in", second.get_by_label("Strength").input_value(), "50 mg")
        ours.check()
        record.equal("and changing one's mind fills the first back",
                     second.get_by_label("Strength").input_value(), "5 mg")
        second.get_by_role("radio", name="Neither, I will type it").check()
        record.equal("typing starts from an empty field", second.get_by_label("Strength").input_value(), "")
        second.get_by_label("Strength").fill("5 mg")
        record.check("still off: a line only one reader saw", confirm.is_disabled())
        third = medicine(3).get_by_role("checkbox", name=re.compile("Only one reader saw this line"))
        record.check("which is not ticked for them", not third.is_checked())
        third.focus()
        page.keyboard.press("Space")
        record.check("answered by keyboard, confirm comes on", confirm.is_enabled())
        page.set_viewport_size({"width": 360, "height": 780})
        record.check("fits a phone without sideways scrolling",
                     page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        ui.shot(record, "two-readers-phone")
        page.set_viewport_size({"width": 1280, "height": 900})
        confirm.click()
        ui.sees(record, "then it is saved", region.get_by_text("The next calls will ask Asha about this."))
        record.equal("as it was chosen", sorted(r["title"] for r in api.rows("care_reminders")
                                                if r["kind"] == "medicine"),
                     ["Amlodipin", "Metformin", "Paracetamol"])

        photo.set_input_files({"name": "x.pdf", "mimeType": "application/pdf", "buffer": pdf(1)})
        form.get_by_role("button", name="Read it").click()
        ui.sees(record, "a PDF says that one reader read it",
                check.get_by_text("Read once: a PDF is read by one reader only."))
        record.equal("and asks for no choice", (check.get_by_role("radio").count(),
                                                check.get_by_text("Two readers").count()), (0, 0))

        record.check("no request left this machine", not ui.blocked, sorted(set(ui.blocked)))
        record.data["db_after"] = api.snapshot()

        ui.fresh()
        page = ui.page
        page.set_viewport_size({"width": 360, "height": 780})
        page.goto(f"{ui.web}/demo")
        page.get_by_role("link", name="Go to the dashboard").first.click()
        title = "Two readers check a prescription"
        things = page.get_by_role("region", name=MORE_THINGS).locator("details").filter(has_text=title)
        things.get_by_text(title, exact=True).click()
        ui.sees(record, "the demo marks the second reading as ours, not a model's",
                things.get_by_text("Our example, not a model"))
        ui.sees(record, "and says that it was not tried live", things.get_by_text("Not tried live yet."))
        record.equal("in the demo too, nothing is chosen", things.locator("input:checked").count(), 0)
        ui.sees(record, "and confirm waits", things.get_by_text("Confirm stays off until you choose."))
        things.get_by_role("radio", name=re.compile("Our example")).check()
        ui.sees(record, "until the visitor chooses", things.get_by_text("Confirm would now be on."))
        record.check("fits a phone", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        record.check("the paper is shown beside the readings",
                     things.locator("img").evaluate("(img) => img.complete && img.naturalWidth > 0"))
        ui.shot(record, "two-readers-demo")
        record.equal("nothing left this machine in the demo", ui.blocked, [])


def _clip(label: str) -> str:
    """The page's script for the player of that name."""
    return f"document.querySelector('audio[aria-label=\"{label}\"]')"


def _checks_of_the_demo(record) -> None:
    """The two checks CI also runs: the two minutes, and that the demo's verdicts are the check's."""
    budget = subprocess.run(["npx", "tsx", "--test", "src/lib/budget.test.ts"], cwd=_REPOSITORY / "frontend",
                            capture_output=True, text=True, timeout=180)
    measured = [line.lstrip("# ") for line in budget.stdout.splitlines() if "demo budget:" in line]
    record.check("the story fits its two minutes, by the test CI runs", budget.returncode == 0,
                 measured[0] if measured else budget.stdout[-600:])
    trace = subprocess.run([sys.executable, str(_REPOSITORY / "scripts/build_demo_trace.py"), "--check"],
                           cwd=_REPOSITORY, capture_output=True, text=True, timeout=180)
    record.check("the demo's verdicts are what the sentence check gives today", trace.returncode == 0,
                 trace.stderr[-300:])


# Whole inside the window, as it stands: nothing here scrolls for the visitor.
_IN_VIEW = "e => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight }"


def _payoff_in_view(ui, record) -> None:
    """On a phone and a small laptop, by both ways in: what the call leaves is on screen, unscrolled."""
    data = json.loads((_REPOSITORY / "frontend/src/lib/demo/data.json").read_text(encoding="utf-8"))
    moment = json.loads((_REPOSITORY / "frontend/src/lib/demo/moment.json").read_text(encoding="utf-8"))
    call = next(c for p in data["people"] for c in p["calls"] if c["key"] == moment["call"])
    english = call["captions"]["english"][moment["turns"][-1]]
    screens = [("/", 360, 780), ("/", 1280, 720), ("/demo", 360, 780), ("/demo", 1280, 720), ("/", 390, 844)]
    pages = []
    for path, width, height in screens:  # side by side: each plays the whole moment
        page = ui.context.new_page()
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{ui.web}{path}")
        page.get_by_role("button", name=re.compile("^Play the moment")).click()
        pages.append((f"{path} at {width}×{height}", page))
    scrolls, theirs = pages.pop()  # this one is scrolled by hand
    theirs.get_by_role("list", name="Inside the call").wait_for()
    theirs.mouse.wheel(0, 40)
    theirs.wait_for_function("window.scrollY > 0")
    theirs.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")

    # In the timeline: the same words are also folded away under For engineers.
    caption = lambda page: page.get_by_role("list", name="Inside the call").get_by_text(english)

    def seen(name: str, page, locator) -> None:
        try:
            page.wait_for_function(_IN_VIEW, arg=locator.element_handle(timeout=45_000), timeout=6_000)
            record.check(name, True)
        except Exception as error:
            record.check(name, False, type(error).__name__)

    for where, page in pages:
        seen(f"her reply's English is on screen while she says it, {where}", page, caption(page))
    for where, page in pages:
        page.get_by_role("button", name="Play it again").wait_for(timeout=45_000)
        note = page.get_by_text("Amlodipine, this morning: forgot")
        seen(f"the missed dose is on screen when the sound ends, {where}", page, note)
        seen(f"with her reply's English still there, {where}", page, caption(page))
    theirs.get_by_role("button", name="Play it again").wait_for(timeout=45_000)
    record.equal("a visitor who scrolled for themselves is left where they are", theirs.evaluate("window.scrollY"), 0)
    theirs.emulate_media(reduced_motion="reduce")
    record.equal("and nothing glides for someone who asked for less motion",
                 theirs.evaluate("getComputedStyle(document.documentElement).scrollBehavior"), "auto")
    for _, page in [*pages, (scrolls, theirs)]:
        page.close()


def _in_the_morning(ui, record) -> None:
    """The last step at seven in India, before the story's call has been made by the clock on the wall."""
    page = ui.context.new_page()
    page.set_default_timeout(20_000)
    page.clock.set_system_time(datetime.now(ZoneInfo("Asia/Kolkata")).replace(hour=7, minute=0, second=0))
    name = "at seven in the morning the card names this morning, as Asha's question does"
    try:
        page.goto(f"{ui.web}/demo#how")
        page.get_by_role("button", name="This is right, confirm").click()
        page.get_by_role("button", name="Your turn").click()
        page.get_by_role("heading", name="Call Basanti about this").wait_for()
        text = page.locator("main").inner_text()
        record.check(name, "Forgot Amlodipine this morning" in text and "yesterday" not in text.lower(), text[:500])
        page.get_by_role("button", name="We talked today").click()
        ui.sees(record, "and a talk that morning is counted", page.get_by_text("You talked on 1 day this week."))
    except Exception as error:
        record.check(name, False, type(error).__name__)
    page.close()


def _demo_story(ui, record, sounds: list) -> bool:
    """From the landing page through all four steps, on a small phone. False if it could not start."""
    page = ui.page
    demo = _REPOSITORY / "frontend/src/lib/demo"
    trace = json.loads((demo / "trace.json").read_text(encoding="utf-8"))
    moment = json.loads((demo / "moment.json").read_text(encoding="utf-8"))
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    play_moment = lambda: page.get_by_role("button", name=re.compile("^Play the moment"))
    main = page.locator("main")
    stages = page.get_by_role("list", name="Inside the call")
    each_stage = lambda: stages.locator(":scope > li").all_inner_texts()

    def playing(name: str, label: str, after: float = 0.5):
        try:
            page.wait_for_function(
                f"() => {{ const a = {_clip(label)}; return !!a && !a.paused && a.currentTime > {after} }}", timeout=15_000)
            record.check(name, True)
        except Exception as error:
            record.check(name, False, type(error).__name__)

    def press(label: str):
        """By keyboard, as far as the story's own buttons go."""
        button(label).focus()
        page.keyboard.press("Enter")

    def on(title: str):
        ui.sees(record, f"reaches '{title}'", page.get_by_role("heading", level=1, name=title))
        width = page.evaluate("document.documentElement.scrollWidth")
        record.check(f"'{title}' fits a phone without sideways scrolling", width <= 360, width)
        record.equal(f"'{title}' has both the whole call and the dashboard in reach",
                     (button("Play the whole call").count(), page.get_by_role("link", name="Go to the dashboard").count()),
                     (1, 1))

    record.check("the landing page opens", page.goto(f"{ui.web}/").ok)
    record.equal("the landing page downloads no sound by itself", sounds, [])
    try:
        play_moment().click(timeout=10_000)
    except Exception as error:
        record.check("one click plays the moment", False, type(error).__name__)
        return False
    playing("one click plays the moment", "The moment")
    record.equal("and only its own stretch of the call is fetched",
                 sorted({url.rsplit("/", 1)[1] for url in sounds}), [f"{moment['call']}-moment.m4a"])
    ui.sees(record, "who is at work is shown as it plays", stages.get_by_text("Bulbul asks"))
    button("Pause").click()
    record.check("it can be paused", page.evaluate(f"{_clip('The moment')}.paused"))
    button("Play on").click()
    record.equal("nothing is in the note before the reply ends",
                 stages.get_by_text("this morning: forgot").count(), 0)
    try:
        stages.get_by_text("I have not taken that one yet").wait_for(timeout=20_000)
        record.check("her words arrive when she says them", True)
    except Exception as error:
        record.check("her words arrive when she says them", False, type(error).__name__)
    try:
        stages.get_by_text("Amlodipine, this morning: forgot").wait_for(timeout=40_000)
        record.check("the missed dose drops into the note when the reply ends", True,
                     page.evaluate(f"{_clip('The moment')}.currentTime"))
    except Exception as error:
        record.check("the missed dose drops into the note when the reply ends", False, type(error).__name__)
    record.check("the timeline says what a call does today, and that the call is older",
                 "Today's check, on this older call: after a medicine, only fixed lines." in stages.inner_text(),
                 stages.inner_text())
    joined = [s for s in each_stage() if "pause" in s.lower() and "check" in s.lower()]
    record.equal("no stage says the check ran in the recorded pause", joined, [])
    ui.shot(record, "demo-moment")
    button("What if it says the wrong thing?").click()
    said = stages.inner_text()
    record.check("a slip swapped in is not spoken, and a fixed line takes its place",
                 "Today none of this would be spoken." in said and trace["moment"]["swap"][0]["now"] in said, said)
    record.equal("and no pause is claimed for a reply the call never had",
                 [s for s in each_stage() if "pause" in s.lower()], [])
    record.equal("and nothing swapped in is given a voice", stages.get_by_role("button", name="Hear it").count(), 0)
    ui.shot(record, "demo-wrong-thing")
    button("Back to what Asha said").click()
    fold = page.locator("summary", has_text="For engineers")
    arrow = fold.locator("svg")
    record.check("what is folded shows an arrow", arrow.is_visible())
    fold.click()
    ui.sees(record, "the requests and the code are folded under For engineers",
            page.get_by_text("The request our code sends"))
    try:  # it turns, so it is waited for
        page.wait_for_function("e => getComputedStyle(e).rotate === '90deg'", arg=arrow.element_handle(), timeout=5_000)
        record.check("and the arrow turns when it opens", True)
    except Exception as error:
        record.check("and the arrow turns when it opens", False, type(error).__name__)
    inner = page.locator("summary", has_text="The request our code sends").first.locator("svg")
    record.check("and the arrows inside it stay as they were", inner.evaluate("e => getComputedStyle(e).rotate") != "90deg")
    fold.click()

    button("Play the whole call").click()
    playing("the whole call is one tap away", "Play the whole call")
    record.check("and one sound plays at a time", page.evaluate(f"{_clip('The moment')}.paused"))

    page.get_by_role("link", name="How did she know?").click()
    on("How did she know?")
    ui.sees(record, "says that the people are invented", page.get_by_text("are invented"))
    ui.sees(record, "shows the page that was read", page.get_by_role("img", name=re.compile("sample")))
    ui.sees(record, "and where the reading was not sure", page.get_by_text("Not sure of the frequency"))
    asks = page.get_by_text("Asha will ask about")
    ui.sees(record, "what Asha will ask is shown before confirming", asks)
    record.check("what Asha will ask is what the recording asked",
                 " and ".join(trace["asked_about"]) in asks.inner_text(), asks.inner_text())
    amlodipine = page.get_by_role("list", name="What was read").get_by_label("Amlodipine")
    amlodipine.select_option("")
    record.check("a change shows at once in what she will ask", "Amlodipine" not in asks.inner_text(), asks.inner_text())
    ui.shot(record, "demo-paper")

    press("This is right, confirm")
    on("What reached Ananya")
    record.equal("a keyboard is taken to the new step", page.evaluate("document.activeElement.tagName"), "H1")
    ui.sees(record, "a confirmation the recording was not made with is said so",
            page.get_by_text("You confirmed something else"))
    press("Your turn")
    on("Your turn")
    text = main.inner_text()
    record.check("a medicine left out is not 'forgotten'",
                 "You confirmed something else" in text and "Forgot Amlodipine" not in text, text)
    page.get_by_role("link", name="Go to the dashboard").click()
    region = ui.open_parent("Basanti")
    region.locator("li > article").first.wait_for()  # the card is read from the history
    record.check("nor on the dashboard", "Forgot Amlodipine" not in region.inner_text(), region.inner_text()[:600])
    region.get_by_role("button", name="Medicines", exact=True).click()
    ui.sees(record, "which offers the recording's medicines instead",
            region.get_by_role("button", name="Use both, as recorded"))

    page.get_by_role("link", name="Follow the story").click()
    page.get_by_role("button", name="How did she know?").click()
    press("This is right, confirm")
    on("What reached Ananya")
    press("Use both, as recorded")
    try:
        page.get_by_text("You confirmed something else").wait_for(state="hidden", timeout=15_000)
        record.check("both can be taken up as recorded", True)
    except Exception as error:
        record.check("both can be taken up as recorded", False, type(error).__name__)
    page.get_by_role("button", name=re.compile("^Hindi")).click()
    ui.sees(record, "the note is read in Hindi", page.locator('main p[lang="hi-IN"]'))
    ui.shot(record, "demo-note-hindi")

    press("Your turn")
    on("Your turn")
    ui.sees(record, "what to ring about", page.get_by_role("heading", name="Call Basanti about this"))
    ui.sees(record, "names the missed tablet", page.get_by_text("Forgot Amlodipine"))
    ui.sees(record, "the first thing to say is Asha's own question", page.get_by_text("Asha's own question."))
    ui.sees(record, "which is where you ring her", page.get_by_text("This is where you ring her."))
    record.equal("and nothing says it is not in the demo", page.get_by_text("not in the demo").count(), 0)
    button("Hear it").click()
    clip = _clip("Hear it")
    try:
        page.wait_for_function(f"() => {{ const a = {clip}; return !!a && !a.paused && a.currentTime > 30 }}", timeout=15_000)
        record.check("it plays from where she asks", True, page.evaluate(f"{clip}.currentTime"))
        page.wait_for_function(f"() => {clip}.paused", timeout=10_000)
        ended = page.evaluate(f"{clip}.currentTime")
        record.check("and stops where the question ends", 34 < ended < 36, ended)
        button("Hear it").click()
        page.wait_for_function(f"() => !{clip}.paused && {clip}.currentTime < 32", timeout=10_000)
        record.check("and can be heard again", True)
    except Exception as error:
        record.check("it plays from where she asks", False, type(error).__name__)
    button("We talked today").click()
    ui.sees(record, "saying that you talked moves the week", page.get_by_text("You talked on 1 day this week."))
    ui.shot(record, "demo-story-end")
    page.get_by_role("link", name="Explore the whole dashboard").click()
    ui.sees(record, "and the dashboard is one click away", page.get_by_role("heading", name="Your family"))
    return True


def judge_demo(run, api, ui):
    with leg(run, "ui-judge-demo", DEMO, ["exported dashboard in Chrome"],
             ["Cloudflare Pages routing (a local static server)",
              "the API is unreachable: the browser refuses every request to it"]) as record:
        ui.fresh()
        # An empty list of dubs, its own: what there is to hear is `ui-dubbed-moment`'s to check.
        ui.context.route("**/demo/dubs.json", lambda route: route.fulfill(json=_dub_list(_moment())))
        page, asked, own = ui.page, [], urlparse(ui.web).netloc
        page.on("request", lambda r: asked.append(f"{r.method} {r.url}")
                if r.url.startswith("http") and urlparse(r.url).netloc != own else None)
        ui.context.route(re.compile(re.escape(str(api.client.base_url).rstrip("/"))), lambda route: route.abort())
        sounds = []
        page.on("request", lambda r: sounds.append(r.url) if r.url.endswith(".m4a") else None)
        page.set_viewport_size({"width": 360, "height": 780})
        _checks_of_the_demo(record)
        try:
            opened = _demo_story(ui, record, sounds)
        finally:  # said even when the story breaks, which asking the API would make it do
            record.equal("nothing was asked of the API or anyone else", asked, [])
        if not opened:
            return
        _payoff_in_view(ui, record)
        _in_the_morning(ui, record)

        # The dashboard, from a fresh load: nothing the story confirmed is left.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(f"{ui.web}/dashboard")
        page.get_by_role("button", name=re.compile("^Sunita")).first.wait_for()
        ui.sees(record, "says that the people are invented", page.get_by_text("these people are invented"))
        ui.shot(record, "demo-family")

        region = ui.open_parent("Sunita")
        record.equal("no link on the page rings anyone", page.locator('a[href^="tel:"]').count(), 0)
        region.get_by_role("button", name="Play recording").first.click()
        playing = "() => { const a = document.querySelector('audio'); return a && a.readyState >= 2 && a.duration > 20 }"
        try:
            page.wait_for_function(playing, timeout=15_000)
            record.check("a whole call can be heard", True, page.evaluate("document.querySelector('audio').duration"))
        except Exception as error:
            record.check("a whole call can be heard", False, type(error).__name__)
        region.get_by_text("Read in…").first.click()
        region.get_by_label("Language", exact=True).first.select_option("bn-IN")
        region.get_by_role("button", name="Translate", exact=True).first.click()
        ui.sees(record, "its note can be read in Bengali", region.locator('p[lang="bn-IN"]'))
        ui.shot(record, "demo-note")

        ui.sees(record, "Sunita's first sentence is ready in Hindi, with no tap", region.locator('p[lang="hi-IN"]'))
        ui.sees(record, "with one line of hers for the family",
                region.get_by_text("My granddaughter phoned this morning."))

        region = ui.open_parent("Basanti")
        calls, medicines = region.locator("li > article"), ("Metformin", "Amlodipine")
        calls.first.wait_for()
        record.equal("no call names a medicine before it is confirmed",
                     (calls.count(), [m for m in medicines if m in calls.first.text_content()]), (1, []))
        region.get_by_role("button", name="Medicines", exact=True).click()
        ui.sees(record, "the sample page is shown", region.get_by_role("img", name=re.compile("sample")))
        ui.shot(record, "demo-prescription")
        region.get_by_role("button", name="This is right, confirm").click()
        ui.sees(record, "its medicines can be confirmed", region.get_by_text("The next calls will ask Basanti"))
        region.get_by_role("button", name="Call history", exact=True).click()
        ui.sees(record, "confirming brings the call that asks about them",
                calls.filter(has_text="Metformin"))
        record.equal("by name, as the newest call",
                     (calls.count(), [m for m in medicines if m in calls.first.text_content()]),
                     (2, list(medicines)))
        ui.shot(record, "demo-asked-by-name")
        card = page.get_by_role("region", name="Say it in their language")
        card.get_by_role("group", name="Ready sentences").get_by_role("button").first.click()
        ui.sees(record, "a ready sentence is said in Odia", card.locator('p[lang="or-IN"]'))
        record.equal("and nothing to type that the demo cannot translate", card.get_by_role("textbox").count(), 0)
        page.set_viewport_size({"width": 360, "height": 780})
        record.check("fits a phone without sideways scrolling",
                     page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        ui.shot(record, "demo-phone")
        page.get_by_role("button", name="Exit demo").click()
        page.wait_for_url(f"{ui.web}/")
        page.get_by_role("link", name="Go to the dashboard").click()
        ui.sees(record, "the landing page leads straight to the demo's dashboard",
                page.get_by_text("these people are invented"))
        page.get_by_role("button", name="Exit demo").click()
        page.wait_for_url(f"{ui.web}/")
        page.goto(f"{ui.web}/dashboard")
        ui.sees(record, "leaving it asks for a sign-in again", page.get_by_label("Password"))
        record.equal("still nothing was asked of the API or anyone else", asked, [])


def dashboard_without_a_server(run, api, ui):
    with leg(run, "ui-no-server", DEMO, ["a dashboard built with no server address, in Chrome"],
             ["Cloudflare Pages routing (a local static server)"]) as record:
        folder = Path(tempfile.mkdtemp(prefix="namasteparent-noserver-"))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = None
        try:
            if not ui.build_without_server(folder):
                record.check("it builds", False, "see logs/build-no-server.log")
                return
            server = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("pages_server.py")), "--root", str(folder / "site"),
                 "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            web = f"http://127.0.0.1:{port}"
            for _ in range(100):
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.1)
            ui.fresh()
            page = ui.page
            sign = lambda: [page.get_by_role("link", name=name, exact=True).count() for name in ("Sign in", "Get started")]
            page.goto(f"{web}/")
            ui.sees(record, "the landing page offers your own copy", page.get_by_role("link", name="Run your own copy"))
            record.equal("and no sign-in that could not work", sign(), [0, 0])
            page.goto(f"{web}/dashboard")
            page.wait_for_url(f"{web}/login")
            ui.sees(record, "a dashboard says how to run one",
                    page.get_by_role("link", name="How to run it"))
            record.equal("a build without a server offers no sign-in", page.get_by_label("Password").count(), 0)
            ui.shot(record, "no-server")
            page.get_by_role("link", name="Just looking? Try the demo").click()
            ui.sees(record, "and the demo works all the same", page.get_by_role("heading", level=1, name="The moment"))
        finally:
            if server:
                server.terminate()
                server.wait(timeout=10)
            shutil.rmtree(folder, ignore_errors=True)


# --- ask her for me ------------------------------------------------------------

ASK = "ask-her"
# A marker no transcript or database could hold by chance: it stands for the recording.
RECORDING = b"\x1aE\xdf\xa3" + b"verify-voice-note-marker" * 40
PHYSIO = "Did the physio come?"
THEIR_ANSWER = "haan, physio subah aaya tha"
ASKED_CALL = "\n".join([
    "Assistant: Aapke bete ne poochha hai: kya physio aaya tha?",
    f"User: {THEIR_ANSWER}",
    "Assistant: Aur neend kaisi rahi?",
    "User: theek se soyi",
])


def confirmed_tablet(api: Api, parent: dict, name: str) -> None:
    paper = api.seed("prescriptions", parent_id=parent["id"], kind="prescription", status="confirmed")
    api.seed("care_reminders", parent_id=parent["id"], prescription_id=paper["id"], kind="medicine",
             title=name, starts_on="2026-01-01", slots=["after_breakfast"])


def ask_her(run, api):
    """A question said or typed, checked, confirmed, asked on a call and answered in their words."""
    with api.leg(run, "api-questions", ASK,
                 [*BACKEND_LIVE, "the gate", "the Dictate client over a real socket", "saving after a call"],
                 [*BACKEND_MOCKED, "Sarvam's Dictate and Decisions APIs (stand-ins built to their documentation)",
                  "Sarvam 105B's note (a fixed answer)", "the end of the voice session is started by the harness"]
                 ) as record:
        _start(api, record)
        auth = api.signed_in()
        api.control("settings", {"SARVAM_LLM_BASE_URL": f"{api.base}/__verify__/sarvam/llm"})
        parent = api.parent(name="Sunita", gender="female", language="od-IN")
        confirmed_tablet(api, parent, "Cardace")
        url = f"/api/parents/{parent['id']}/questions"

        def note(language="od-IN", **dictate):
            if dictate:
                api.control("dictate", dictate)
            return api.call("POST", f"{url}/note?language={language}", content=RECORDING,
                            headers=auth | {"Content-Type": "audio/webm;codecs=opus"})

        def add(text: str, **body) -> httpx.Response:
            return api.call("POST", url, json={"text": text, "language": "en-IN", **body}, headers=auth)

        def listed() -> list[dict]:
            return api.call("GET", url, headers=auth).json()

        sent = lambda: api.state()["dictations"]
        heard = note()
        record.equal("a voice note is heard", (heard.status_code, heard.json().get("questions")), (200, [PHYSIO]))
        record.equal("one request to Dictate for one note", len(sent()), 1)
        form = sent()[0] if sent() else {}
        record.equal("Odia goes to Dictate as or-IN", form.get("language_code"), "or-IN")
        record.equal("with her name, what she knows you by and her confirmed medicine, and nothing else of them",
                     [w["word"] for w in json.loads(form.get("vocabulary") or "[]")], ["Sunita", "Ravi", "Cardace"])
        record.equal("nothing heard is kept until you confirm it", api.rows("family_questions"), [])
        kept = [path for path in api.state()["files"] if b"verify-voice-note-marker" in Path(path).read_bytes()]
        record.equal("nor is the recording, anywhere in the database", kept, [])
        about = note(transcript="ask her whether she took the BP tablet", text="Did you take the BP tablet?",
                     questions=["Did you sleep?"]).json()
        record.equal("a note about a tablet offers no question, and says why",
                     (about.get("questions"), "Ring her, or ask the doctor" in (about.get("refused") or "")),
                     ([], True))
        before = len(sent())
        failed = note(status=500, transcript="x", text="x", questions=[])
        record.equal("a note Dictate could not read is sent once and not again",
                     (failed.status_code, len(sent()) - before), (503, 1))
        record.equal("each note sent is counted against the day's allowance",
                     [row["characters"] for row in api.rows("translation_usage")], [125 * len(sent())])
        api.control("dictate", {"status": 200})

        record.equal("a typed question is kept", add(PHYSIO).status_code, 201)
        for label, text in (("a tablet", "Did you take the BP tablet?"), ("a dose", "Is 500 mg enough?"),
                            ("a confirmed medicine by name", "Is the Cardace finished?"),
                            ("a medicine in Odia", "ଔଷଧ ଖାଇଲେ କି?"), ("a treatment in Tamil", "சிகிச்சை நடந்ததா?"),
                            ("a medicine as people spell it", "Aushadh ghetla ka?"),
                            ("a confirmed medicine in Hindi letters", "क्या कार्डेस ली?"),
                            ("a dose without the word", "Can you skip tonight's and take two tomorrow?")):
            record.equal(f"a question that names {label} is not saved", add(text).status_code, 422)
        code = add("What is the OTP you just got?")
        record.equal("a question that asks for a code is not saved, and says why",
                     (code.status_code, "Asha never asks for codes" in code.json().get("detail", "")), (422, True))
        record.equal("the gate reads what was heard as well as what was cleaned",
                     add("Did you sleep well?", heard="goli kha li kya, aur neend?").status_code, 422)
        record.equal("only the one that passed is stored", [q["text"] for q in api.rows("family_questions")], [PHYSIO])
        add("How was the wedding?")
        add("Did you water the plants?")
        add("Did you call Meena?")
        full = add("One too many?")
        record.equal("four wait at most", (full.status_code, len(api.rows("family_questions"))), (409, 4))

        start = api.control(f"start-call/{parent['id']}/none")
        record.equal("a call is given the two that have waited longest",
                     [q["text"] for q in start["context"]["questions"]], [PHYSIO, "How was the wedding?"])

        def finished(picks: dict, put: dict | None = None) -> None:
            """A call that had what was waiting, ended as the agent ends it. `put` is the line in
            which Asha put each question: one she never got to has none."""
            log = api.seed("call_logs", parent_id=parent["id"], status="in-progress")
            api.control(f"start-call/{parent['id']}/{log['id']}")
            api.control("decisions", {"answers": picks, "put": put or {}, "status": 200, "raw": None})
            api.control("finalize", {"call_id": log["id"], "parent": parent, "transcript": ASKED_CALL})
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if all(q["counted_call_id"] == log["id"] for q in api.rows("family_questions")
                       if q["call_id"] == log["id"]):
                    found = api.call("GET", f"/api/parents/{parent['id']}/logs", headers=auth).json()
                    call = next(c for c in found if c["id"] == log["id"])
                    if call["status"] == "completed" and not call["evidence_pending"]:
                        return
                time.sleep(0.2)
            raise TimeoutError("the call was not finished")

        by_text = lambda: {q["text"]: q for q in listed()}
        first, second = ["line_0", 0.93], ["line_2", 0.93]  # Asha's two lines
        finished({PHYSIO: ["line_1", 0.93]}, {PHYSIO: first, "How was the wedding?": second})
        physio, wedding = by_text()[PHYSIO], by_text()["How was the wedding?"]
        record.equal("the answer comes back as a line of the transcript",
                     (physio["status"], physio["answer"]), ("answered", THEIR_ANSWER))
        record.equal("with what it answered", physio["answer_to"],
                     "Aapke bete ne poochha hai: kya physio aaya tha?")
        record.equal("one with no answer waits for the next call",
                     (wedding["status"], wedding["unanswered"]), ("waiting", 1))
        finished({}, {"How was the wedding?": second})
        record.equal("after two calls that asked and heard nothing it comes back to you",
                     by_text()["How was the wedding?"]["status"], "returned")
        water = by_text()["Did you water the plants?"]
        record.equal("a question Asha never got to is not counted as asked",
                     (water["status"], water["unanswered"], water["unreached"]), ("waiting", 0, 1))
        api.control("settings", {"NOTE_EVIDENCE": False})
        finished({})
        water = by_text()["Did you water the plants?"]
        record.equal("without the Decisions model it is kept for one more call",
                     (water["status"], water["unchecked"]), ("waiting", 1))
        finished({})
        water = by_text()["Did you water the plants?"]
        record.equal("and after that only that the calls had it is said",
                     (water["status"], water["answer"]), ("had", None))
        gone = api.call("DELETE", f"{url}/{physio['id']}", headers=auth)
        record.equal("a question can be removed", (gone.status_code, PHYSIO in by_text()), (204, False))
        stranger = api.register("other@example.com")
        other = bearer(stranger.json()["access_token"])
        record.equal("another family sees and adds none",
                     (api.call("GET", url, headers=other).status_code,
                      api.call("POST", url, json={"text": PHYSIO, "language": "en-IN"}, headers=other).status_code),
                     (403, 403))
        record.data["db_after"] = api.snapshot()


def ask_her_in_the_browser(run, api, ui):
    """Recorded in the page, checked, saved, and what came of earlier ones; and the demo's sample."""
    with api.leg(run, "ui-ask-her", ASK,
                 [*UI_LIVE, "the browser's own recorder, with Chrome's stand-in microphone"],
                 [*UI_MOCKED, "Sarvam's Dictate API (a stand-in built to its documentation)",
                  "the clock, moved on to where the recording stops by itself"]) as record:
        _start(api, record)
        parent = api.parent(name="Sunita", gender="female", language="hi-IN")
        call = api.seed("call_logs", parent_id=parent["id"], status="completed", transcript=ASKED_CALL,
                        summary="Slept well.")
        question = lambda text, **more: api.seed("family_questions", parent_id=parent["id"], text=text,
                                                 language="en-IN", **more)
        question(PHYSIO, status="answered", call_id=call["id"], answer=THEIR_ANSWER,
                 answer_to="Aapke bete ne poochha hai: kya physio aaya tha?")
        question("How was the wedding?", status="returned", unanswered=2, call_id=call["id"])
        question("Did you water the plants?", status="had", call_id=call["id"])
        question("Did the plumber come?", status="returned", unreached=3, call_id=call["id"])
        ui.fresh()
        ui.context.grant_permissions(["microphone"], origin=ui.web)
        page = ui.page
        page.clock.install()
        ui.dashboard()
        region = ui.open_parent("Sunita")
        box = region.get_by_role("region", name="Anything you want Asha to ask?")
        card = region.get_by_role("region", name="Call Sunita")
        ui.sees(record, "the box stands under the card", box)
        ui.sees(record, "it says voice notes have not been tried live", box.get_by_text("not yet tried live"))
        returned = card.get_by_text("No answer yet to your question")
        wedding = returned.filter(has_text="How was the wedding?")
        plumber = returned.filter(has_text="Did the plumber come?")
        ui.sees(record, "a question two calls got no answer to is on the card", wedding)
        ui.sees(record, "and so is one Asha never got to", plumber)
        box.get_by_text("Earlier questions (1)").click()  # three finished ones stay in sight
        ui.sees(record, "an answer is shown as her words", box.get_by_text(THEIR_ANSWER))
        ui.sees(record, "one heard by no model says she had it, on two calls",
                box.get_by_text("Asha had this on two calls. Read them to see if it came up."))
        ui.sees(record, "one asked twice says so", box.get_by_text("Asha asked twice and got no answer."))
        ui.sees(record, "and one she never got to says that instead",
                box.get_by_text("Asha did not get to it in three calls."))
        box.get_by_role("button", name="Read the call").first.click()
        ui.sees(record, "and the call opens at its transcript",
                region.locator(f"#call-{call['id']} details[open]").get_by_text("theek se soyi"))
        wedding.locator("xpath=following-sibling::button").click()
        record.check("asking it yourself takes it off the card", _gone(wedding))
        record.check("and leaves the other one there", plumber.is_visible())

        box.get_by_role("button", name="Record it").click()
        ui.sees(record, "it records", box.get_by_text("Recording. It stops by itself after 25 seconds."))
        page.clock.run_for(3_000)
        record.check("and has not stopped on its own at three seconds",
                     box.get_by_role("button", name="Stop recording").is_visible())
        page.wait_for_timeout(800)  # the microphone's own sound, in real time
        page.clock.run_for(23_000)
        ui.sees(record, "it stops by itself at 25 seconds, and what was heard is shown",
                box.get_by_text("Heard", exact=True))
        sent = api.state()["dictations"]
        record.check("the recording went to Dictate as the browser made it",
                     len(sent) == 1 and sent[0]["file"]["type"] == "audio/webm" and sent[0]["file"]["bytes"] > 500,
                     sent[0]["file"] if sent else sent)
        field = box.get_by_label("The question Asha will ask")
        record.equal("the question is in the box, to read before saving", field.input_value(), PHYSIO)
        box.get_by_role("button", name="Ask this").click()
        ui.sees(record, "it is saved", box.get_by_text("Saved. Asha asks it on the next call."))
        ui.sees(record, "and is on the list for the next call", box.get_by_text("On the list for the next call."))
        field.fill("Did you take the BP tablet?")
        box.get_by_role("button", name="Ask this").click()
        ui.sees(record, "a typed tablet question is refused with a way forward",
                box.get_by_text("Ring her, or ask the doctor."))
        record.equal("and is not saved",
                     [q["text"] for q in api.rows("family_questions") if q["status"] == "waiting"], [PHYSIO])
        field.fill("")

        def record_note(**dictate) -> None:
            api.control("dictate", dictate)
            box.get_by_role("button", name="Record it").click()
            box.get_by_role("button", name="Stop recording").wait_for()
            page.wait_for_timeout(800)
            box.get_by_role("button", name="Stop recording").click()

        record_note(transcript="", text="", questions=[])
        ui.sees(record, "a note with nothing in it says so",
                box.get_by_text("Nothing was heard. Try again nearer the microphone, or type it."))
        record.equal("and draws no empty quotation", box.get_by_text("Heard", exact=True).count(), 0)
        two = ["Did Meena aunty ring?", "Did the gardener come?"]
        record_note(transcript="ask if Meena rang and if the gardener came", text="Did Meena ring?", questions=two)
        ui.sees(record, "a note with two questions offers both",
                box.get_by_text("Two questions. Ask both, or pick one to change first."))
        box.get_by_role("button", name=two[0]).click()
        box.get_by_role("button", name="Ask this").click()
        ui.sees(record, "saving one keeps the other", box.get_by_text("The other question in your note:"))
        box.get_by_role("button", name=two[1]).click()
        box.get_by_role("button", name="Ask this").click()
        ui.sees(record, "a third waiting question is not promised for the next call",
                box.get_by_text("Saved. Two are ahead of it, so it goes with a later call."))
        record.equal("both of the note's questions are stored",
                     [q["text"] for q in api.rows("family_questions") if q["status"] == "waiting"], [PHYSIO, *two])
        record_note(transcript="fan and sari", text="Fan? Sari?",
                    questions=["Did the fan get fixed?", "Did the sari arrive?"])
        box.get_by_role("button", name="Ask both").click()
        ui.sees(record, "with room for one, the first is kept and the list says it is full",
                box.get_by_text("4 questions are already waiting"))
        record.equal("and the other stays on the screen",
                     box.get_by_role("button", name="Did the sari arrive?").count(), 1)
        ui.shot(record, "ask-her")
        page.set_viewport_size({"width": 360, "height": 780})
        record.check("the box fits a phone", page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"))

        ui.fresh()
        page = ui.page
        page.goto(f"{ui.web}/")
        page.get_by_role("button", name=re.compile("^Play the moment")).click()
        page.goto(f"{ui.web}/demo")
        page.get_by_role("link", name="Go to the dashboard").first.click()
        things = page.get_by_role("region", name=MORE_THINGS)
        things.get_by_text("Ask her for me", exact=True).click()
        ui.sees(record, "the demo's sample says it is ours", things.get_by_text(
            "Written by us to show the screen. Not tried live yet."))
        ui.sees(record, "and shows one refused", things.get_by_text("Ring her, or ask the doctor."))
        record.equal("with nothing to play until it has been tried", things.locator("audio").count(), 0)
        box = page.get_by_role("region", name="Details for Sunita").get_by_role(
            "region", name="Anything you want Asha to ask?")
        ui.sees(record, "the sample question is on Sunita's next call", box.get_by_text("On the list for the next call."))
        record.equal("and the demo offers no microphone", box.get_by_role("button", name="Record it").count(), 0)
        record.equal("nothing left this machine", ui.blocked, [])


def _gone(locator) -> bool:
    try:
        locator.first.wait_for(state="hidden", timeout=10_000)
        return True
    except Exception:
        return False


# --- the dubbed moment ---------------------------------------------------------

DUBBING_MOCKED = ["Sarvam Content Studio (a stand-in that hands back the sound it was sent)",
                  "the 15 minutes a job, a look or a download is given shortened to 5 seconds"]
_DEMO_SOUND = _REPOSITORY / "frontend/public/demo"
NOT_HERS = "Dubbed by Content Studio in ready-made voices. Not Basanti's voice."


def _moment() -> dict:
    return json.loads((_REPOSITORY / "frontend/src/lib/demo/moment.json").read_text(encoding="utf-8"))


def _dub(api: Api, out: Path, *args: str, setup: str = "", answer: str = "yes\n"):
    """scripts/dub_demo.py as a person runs it, cut off from everything but this machine. The folder
    beside `out` keeps the job IDs and the files, so a second call with the same `out` can resume."""
    url = f"{api.base}/__verify__/sarvam/dubbing"
    code = (
        f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); from isolation import isolate; "
        f"isolate({{'SARVAM_API_KEY': 'verify-sarvam-key', 'SARVAM_DUBBING_URL': {url!r}}}); "
        f"sys.path.insert(0, {str(_REPOSITORY / 'scripts')!r}); import dub_demo; {setup}\n"
        "dub_demo.WITHIN = 5\n"
        "sys.exit(dub_demo.main(sys.argv[1:]))"
    )
    command = [sys.executable, "-c", code, "--out", str(out), "--work", f"{out}-work", "--every", "0.1", *args]
    return subprocess.run(command, input=answer, capture_output=True, text=True, timeout=120, cwd=_REPOSITORY)


def _saved(out: Path) -> dict:
    manifest = out / "dubs.json"
    return json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {"dubs": {}, "turns": []}


def _loudest(sound: Path, start: float, end: float, work: Path) -> int:
    plain = work / "plain.wav"
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@24000", "-c", "1", str(sound), str(plain)],
                   check=True, capture_output=True)
    with wave.open(str(plain), "rb") as opened:
        samples = array.array("h", opened.readframes(opened.getnframes()))
    return max((abs(v) for v in samples[round(start * 24000) : round(end * 24000)]), default=0)


def dubbing_the_demo(run, api):
    """What the maintainer's script asks of Content Studio, and what it saves. Needs a Mac, as the script does."""
    with api.leg(run, "api-dubbing", DEMO, ["scripts/dub_demo.py", "the dubbing client over a real socket",
                                           "afconvert on this machine"], DUBBING_MOCKED) as record, \
            tempfile.TemporaryDirectory(prefix="namasteparent-dubbing-") as folder:
        _start(api, record)
        work = Path(folder)
        asked = lambda what: [r for r in api.state()["dubbing"] if r["what"] == what]
        quiet = lambda: api.state()["dubbing"] == []
        moment = _moment()

        one = ("--languages", "hi-IN")
        unsure = _dub(api, work / "unsure", *one, answer="\n")
        record.check("the price is said, and nothing is sent without yes",
                     "about ₹" in unsure.stdout and quiet(), unsure.stdout[-300:] + unsure.stderr[-300:])

        other = work / "other"
        other.mkdir()
        clip = f"{moment['call']}-moment.m4a"
        (other / clip).write_bytes((_DEMO_SOUND / clip).read_bytes() + bytes(16))
        refused = _dub(api, work / "refused", *one,
                       setup=f"from pathlib import Path; dub_demo.rebuild_demo.SOUNDS = Path({str(other)!r})")
        record.check("another file is refused, and nothing is sent",
                     refused.returncode != 0 and "not the one the demo plays" in refused.stderr and quiet(),
                     refused.stderr[-300:])

        api.control("dub-answer", {"cloning": True})
        cloned = _dub(api, work / "cloned", *one)
        record.check("a job that says it will clone a voice is dropped before any sound is sent",
                     cloned.returncode == 1 and "Stopped" in cloned.stdout and asked("upload") == []
                     and asked("start") == [], cloned.stdout[-300:])

        api.restore()
        done = _dub(api, work / "out", "--languages", "hi-IN", "en-IN", "bn-IN")
        record.equal("the run ends well", done.returncode, 0)
        bodies = [r["body"] for r in asked("create")]
        record.check("every job asks for one speaker, a ready-made voice and no clone",
                     len(bodies) == 2 and len({b.get("voice_id") for b in bodies}) == 2
                     and all(b.get("voice_cloning") is False and b.get("num_speakers") == 1
                             and b.get("editor_flow") is False and b.get("voice_id") for b in bodies), bodies)
        sent = api.state()["dubbing"]
        record.check("the key goes to the API and to no storage address",
                     all(r["key"] == (r["what"] not in ("upload", "download")) for r in sent) and bool(asked("upload")),
                     sorted({(r["what"], r["key"]) for r in sent}))
        saved = _saved(work / "out")
        record.equal("more than the five files the API lists unless asked are all saved",
                     sorted(saved["dubs"]), ["bn-IN", "en-IN", "hi-IN"])
        turns = saved["turns"]
        overlaps = lambda line, turn, slack=0.0: (line["asha"] == turn["asha"]
            and line["start"] >= turn["start"] - slack and line["end"] <= turn["end"] + slack)
        record.check("each line is heard where its original was",
                     bool(saved["dubs"]) and all(
                         all(any(overlaps(line, turn, 0.5) for turn in turns) for line in dub["lines"])
                         and all(any(overlaps(line, turn, 0.5) for line in dub["lines"]) for turn in turns)
                         for dub in saved["dubs"].values()),
                     {k: [(v["start"], v["end"]) for v in d["lines"]] for k, d in saved["dubs"].items()})
        answer = next((i for i, turn in enumerate(turns) if not turn["asha"]), 0)
        if answer and "hi-IN" in saved["dubs"]:
            sound = work / "out" / saved["dubs"]["hi-IN"]["file"]
            pause = _loudest(sound, turns[answer - 1]["end"] + 0.3, turns[answer]["start"] - 0.3, work)
            spoken = _loudest(sound, turns[answer]["start"], turns[answer]["end"], work)
            record.check("the pause before she answers stays", pause < 600 < spoken,
                         {"loudest in the pause": pause, "loudest in her answer": spoken})
        else:
            record.check("the pause before she answers stays", False, "nothing was saved")

        # A run that has been paid for is not lost.
        said = lambda done: (done.stdout + done.stderr)[-700:]
        spent = lambda since=0: [r["what"] for r in api.state()["dubbing"][since:]
                                 if r["what"] in ("create", "upload", "start")]
        api.restore()
        api.control("dub-answer", {"stumble": {"status": 1, "exports": 1, "download": 1}})
        stumbled = _dub(api, work / "stumbled", *one)
        record.check("one failed look or download does not lose a paid job",
                     stumbled.returncode == 0 and list(_saved(work / "stumbled")["dubs"]) == ["hi-IN"]
                     and len(asked("start")) == 2, said(stumbled))

        api.restore()
        api.control("dub-answer", {"stumble": {"download": 10_000}})
        stopped = _dub(api, work / "stopped", *one)
        record.check("a run that stops says how to finish it without paying again",
                     stopped.returncode == 1 and "--resume" in stopped.stdout and "dub_1" in stopped.stdout,
                     said(stopped))
        api.control("dub-answer", {"stumble": {}})
        before = len(api.state()["dubbing"])
        resumed = _dub(api, work / "stopped", "--resume", answer="")
        record.check("--resume finishes it, making and starting nothing",
                     resumed.returncode == 0 and list(_saved(work / "stopped")["dubs"]) == ["hi-IN"]
                     and spent(before) == [], {"spent": spent(before), "said": said(resumed)})

        api.restore()
        api.control("dub-answer", {"refuse_start": "dub_2"})
        _dub(api, work / "half", *one)
        before = len(api.state()["dubbing"])
        resumed = _dub(api, work / "half", "--resume", answer="")
        record.check("--resume never starts a job that never started",
                     resumed.returncode == 1 and "was never started" in resumed.stdout and spent(before) == [],
                     {"spent": spent(before), "said": said(resumed)})

        api.restore()
        api.control("dub-answer", {"longer": 1.1})
        long = _dub(api, work / "long", *one)
        dubs = _saved(work / "long")["dubs"]
        if "hi-IN" in dubs:
            sound = work / "long" / dubs["hi-IN"]["file"]
            late = _loudest(sound, 5.0, 5.8, work)  # her line's extra second, before the answer at 6.04
            astray = _loudest(sound, 9.9, 10.9, work)  # where its end would land if the cut split it
            record.check("a first line that runs long is heard whole, before her answer",
                         late > 3000 and astray < 600, {"after her line": late, "after the answer": astray})
        else:
            record.check("a first line that runs long is heard whole, before her answer", False, said(long))


def _dub_list(moment: dict, *codes: str) -> dict:
    """A list of the leg's own, never the real `dubs.json`: it holds before a run and after it."""
    lines = {"hi-IN": "पहली पंक्ति", "en-IN": "Line one"}
    turns = [{"asha": True, "start": 0.2, "end": 4.66}, {"asha": False, "start": 6.04, "end": 9.64},
             {"asha": True, "start": 11.14, "end": 21.32}]
    dubs = {code: {"file": f"{moment['call']}-moment.{code}.m4a", "on": "2026-12-30",
                   "lines": [{"asha": True, "start": 0.2, "end": 2.8, "text": lines[code]}]} for code in codes}
    return {"clip_sha256": moment["sha256"], "turns": turns, "dubs": dubs}


def _silence(seconds: float) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as written:
        written.setnchannels(1)
        written.setsampwidth(2)
        written.setframerate(24000)
        written.writeframes(bytes(2 * round(seconds * 24000)))
    return out.getvalue()


def _with_dubs(page, moment: dict, *codes: str) -> None:
    """The site's list of dubs is the leg's, and each dub is three seconds of silence."""
    page.route("**/demo/dubs.json", lambda route: route.fulfill(json=_dub_list(moment, *codes)))
    page.route(re.compile(r"-moment\.[a-z]{2}-IN\.m4a$"),
               lambda route: route.fulfill(body=_silence(3), content_type="audio/wav"))


def _where_the_dubs_appear(ui, record, moment: dict) -> None:
    """On a phone and a small laptop, by both ways in: when the sound ends, what there is to hear
    next is on screen with the note and the way on, and nothing was scrolled by hand or by a check."""
    screens = [("/", 360, 780), ("/", 1280, 720), ("/demo", 360, 780), ("/demo", 1280, 720)]
    pages = []
    for path, width, height in screens:  # side by side: each plays the whole moment
        page = ui.context.new_page()
        page.set_viewport_size({"width": width, "height": height})
        _with_dubs(page, moment, "en-IN", "hi-IN")
        page.goto(f"{ui.web}{path}")
        page.get_by_role("button", name=re.compile("^Play the moment")).click()
        pages.append((f"{path} at {width}×{height}", page))
    for where, page in pages:
        name = f"the note, the dubs and the way on are on screen when the sound ends, {where}"
        try:
            page.get_by_role("button", name="Play it again").wait_for(timeout=45_000)
            page.get_by_role("button", name="Hear it in Hindi").wait_for()
            call = page.get_by_role("list", name="Inside the call")
            things = [call.locator("[data-caption]").last,  # her reply, with its English
                      call.get_by_text("this morning: forgot"),
                      page.get_by_role("button", name="Hear it in Hindi"),
                      page.get_by_role("button", name="Hear it in English"),
                      page.locator("[data-onward] > div:last-child > *")]
            for thing in things:
                page.wait_for_function(_IN_VIEW, arg=thing.element_handle(), timeout=6_000)
            record.check(name, True, [t.bounding_box() for t in things])
        except Exception as error:
            record.check(name, False, type(error).__name__)
        page.close()


def dubbed_moment_in_the_browser(run, api, ui):
    with leg(run, "ui-dubbed-moment", DEMO, ["exported dashboard in Chrome"],
             ["Cloudflare Pages routing (a local static server)",
              "lists of dubs of the leg's own, one empty and one with two, put in place of the real one",
              "three seconds of silence standing in for a dub's sound"]) as record:
        moment = _moment()

        def visit(*codes: str):
            ui.fresh()
            page, fetched = ui.page, []
            page.on("request", lambda r: fetched.append(r.url.rsplit("/", 1)[1]))
            _with_dubs(page, moment, *codes)
            page.set_viewport_size({"width": 360, "height": 780})
            page.goto(f"{ui.web}/")
            page.get_by_role("button", name=re.compile("^Play the moment")).click()
            page.wait_for_function(f"() => {{ const a = {_clip('The moment')}; return !!a && !a.paused && a.currentTime > 0.3 }}")
            return page, fetched

        def to_the_end(page):
            page.evaluate(f"(() => {{ const a = {_clip('The moment')}; a.currentTime = a.duration - 0.3 }})()")
            page.get_by_role("button", name="Play it again").wait_for()

        offered = lambda page: page.get_by_role("button", name=re.compile("^(Hear it|Pause|Play on) (in )?(Hindi|English)$"))
        hindi = lambda page, state: page.get_by_role("button", name=f"{state} Hindi", exact=True)
        sound = lambda page: page.evaluate(
            f"(() => {{ const a = {_clip('The moment in Hindi')}; return [a.paused, a.currentTime] }})()")

        page, fetched = visit()
        to_the_end(page)
        for _ in range(100):  # asked for now, or, wrongly, long before: either way it is waited for
            if "dubs.json" in fetched:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(300)
        record.equal("with no dub made, no other language is offered",
                     (offered(page).count(), "dubs.json" in fetched), (0, True))

        page, fetched = visit("en-IN", "hi-IN")
        page.wait_for_timeout(500)
        record.equal("no other language is offered before the original has been heard to its end",
                     (offered(page).count(), "dubs.json" in fetched), (0, False))
        to_the_end(page)
        ui.sees(record, "then the moment can be heard in another language", offered(page))
        record.equal("Hindi first, then English", [t.strip() for t in offered(page).all_inner_texts()],
                     ["Hindi", "English"])
        ui.sees(record, "the label says whose voice it is not", page.get_by_text(NOT_HERS))
        record.equal("and no dub is downloaded until it is asked for",
                     [name for name in fetched if "-IN.m4a" in name], [])
        page.get_by_role("button", name="Play it again").click()
        page.wait_for_function(f"() => !{_clip('The moment')}.paused")
        hindi(page, "Hear it in").click()

        def playing(page) -> None:
            page.wait_for_function(
                f"() => {{ const a = {_clip('The moment in Hindi')}; return !a.paused && a.currentTime > 0.3 }}")

        try:
            playing(page)
            record.check("a tap plays the dub", True)
        except Exception as error:
            record.check("a tap plays the dub", False, type(error).__name__)
        record.check("and the original stops, so one voice is heard", page.evaluate(f"{_clip('The moment')}.paused"))
        subtitle = page.get_by_role("list", name="Subtitles in Hindi").locator("li[aria-current]")
        ui.sees(record, "its subtitle is marked as it is said", subtitle.filter(has_text="पहली पंक्ति"))
        try:
            page.wait_for_function(_IN_VIEW, arg=page.get_by_role("list", name="Subtitles in Hindi").element_handle(), timeout=6_000)
            record.check("and its subtitles are on screen", True)
        except Exception as error:
            record.check("and its subtitles are on screen", False, type(error).__name__)
        record.check("it all fits a phone", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                     page.evaluate("document.documentElement.scrollWidth"))
        ui.shot(record, "dubbed-moment")

        try:
            page.get_by_role("button", name=re.compile("Hindi$")).click()
            hindi(page, "Play on in").wait_for(timeout=2_000)
            paused, at = sound(page)
            record.check("a second tap pauses the dub", paused and at > 0, {"paused": paused, "at": at})
            page.wait_for_timeout(300)
            hindi(page, "Play on in").click()
            hindi(page, "Pause").wait_for(timeout=2_000)
            record.check("and a third plays on from there", sound(page)[1] >= at, sound(page))
            hindi(page, "Hear it in").wait_for(timeout=10_000)
            record.check("when it ends, the button offers it again", sound(page)[0])
            hindi(page, "Hear it in").click()
            page.wait_for_timeout(200)
            record.check("from the beginning", sound(page)[1] < 2, sound(page))
        except Exception as error:
            record.check("a second tap pauses the dub", False, type(error).__name__)

        _where_the_dubs_appear(ui, record, moment)

        for codes, says in (((), "Not tried live yet."), (("hi-IN",), "Recorded from Content Studio")):
            ui.fresh()
            page = ui.page
            _with_dubs(page, moment, *codes)
            page.goto(f"{ui.web}/")
            page.get_by_role("button", name=re.compile("^Play the moment")).click()
            page.goto(f"{ui.web}/demo")
            page.get_by_role("link", name="Go to the dashboard").first.click()
            things = page.get_by_role("region", name=MORE_THINGS)
            things.get_by_text("Hear her in your language", exact=True).click()
            exhibit = things.locator("details").filter(has_text="Hear her in your language")
            ui.sees(record, f"the dashboard's card says each voice is its own job, {len(codes)} dubs",
                    exhibit.get_by_text("its own job"))
            ui.sees(record, f"and says '{says}', {len(codes)} dubs", exhibit.get_by_text(says))
            record.equal(f"with a way to hear it only when there is one, {len(codes)} dubs",
                         exhibit.get_by_role("link", name="Play the moment").count(), len(codes))
        record.equal("nothing left this machine", ui.blocked, [])


def before_the_page_is_ready(run, api, ui):
    """The exported pages can be seen before their scripts arrive. Nothing pressed then may be lost."""
    with leg(run, "ui-before-the-page-is-ready", "accounts-and-sign-in", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        ready_to_press = ("[...document.querySelectorAll('button, input, select, textarea')]"
                          ".filter((e) => !e.matches(':disabled')).map((e) => e.outerHTML.slice(0, 80))")

        def held_back(path: str):
            """The page with its scripts not yet arrived, and what lets them arrive."""
            ui.fresh()
            page, held, holding = ui.page, [], [True]

            def script(route):
                held.append(route) if holding else route.continue_()

            page.route("**/*.js*", script)
            page.goto(f"{ui.web}{path}", wait_until="commit")

            def arrive():
                holding.clear()
                for route in held:
                    route.continue_()

            return page, arrive

        page, arrive = held_back("/login")
        email = page.get_by_label("Email")
        email.wait_for()
        record.equal("nothing on the sign-in page can be pressed or filled in before its scripts arrive",
                     page.evaluate(ready_to_press), [])
        arrive()
        email.fill(EMAIL)
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Sign in", exact=True).click()
        ui.sees(record, "then what was typed signs them in", page.get_by_role("heading", name="Your family"))
        record.check("and no form sent itself", "?" not in page.url, page.url)

        for path in ("/", "/demo"):
            page, arrive = held_back(path)
            play = page.get_by_role("button", name=re.compile("^Play the moment"))
            play.wait_for()
            record.equal(f"nothing on {path} can be pressed before its scripts arrive",
                         page.evaluate(ready_to_press), [])
            arrive()
            play.click()
            try:
                page.wait_for_function(f"() => {{ const a = {_clip('The moment')}; return !!a && !a.paused }}", timeout=15_000)
                record.check(f"then one tap on {path} plays the moment", True)
            except Exception as error:
                record.check(f"then one tap on {path} plays the moment", False, type(error).__name__)


# --- the harness itself --------------------------------------------------------

# What a page's own script could do to make a noise: a player never put on the page, one that
# starts itself, and turning the sound back up.
_MAKE_NOISE = """async () => {
  const settle = () => new Promise((done) => setTimeout(done, 200));
  const first = document.querySelector('audio');
  const never = new Audio(first.src);
  await never.play().catch(() => {});
  const itself = Object.assign(document.createElement('audio'), { autoplay: true, src: first.src });
  document.body.append(itself);
  await settle();
  first.muted = false;
  first.volume = 1;
  await settle();
  return { 'a player never on the page': never, 'one that starts itself': itself, 'one turned back up': first };
}"""


def harness_quiet(run, api, ui):
    """The demo's first tap, in both engines, with nothing coming out of the speakers."""
    with leg(run, "harness-quiet", "test-harness",
             ["Chrome and WebKit on this machine", "exported dashboard"],
             ["Cloudflare Pages routing (a local static server)"]) as record:
        for engine in browsers.ENGINES:
            browser = browsers.start(ui.playwright, engine)
            try:
                context = browser.new_context(viewport={"width": 390, "height": 780})
                context.route("**/*", ui._guard)
                page = context.new_page()
                page.set_default_timeout(30_000)
                page.goto(f"{ui.web}/")
                page.get_by_role("button", name=re.compile("^Play the moment")).click()
                page.wait_for_function(
                    "() => { const a = document.querySelector('audio'); return !!a && !a.paused && a.currentTime > 0 }",
                    timeout=20_000)
                heard = page.evaluate("[...document.querySelectorAll('audio')].map((a) => [a.muted, a.volume])")
                record.check(f"{engine}: a recording plays, with its sound off",
                             bool(heard) and all(muted and volume == 0 for muted, volume in heard), heard)
                loud = page.evaluate(
                    f"async () => Object.entries(await ({_MAKE_NOISE})()).filter(([, a]) => !a.muted).map(([n]) => n)")
                record.equal(f"{engine}: nor can a page's own script turn it on", loud, [])
                path = f"screenshots/quiet-{engine}.png"
                page.screenshot(path=str(run / path))
                record.data["artifacts"].append(path)
            finally:
                browser.close()
        record.equal("no other file in the repository starts a browser",
                     browsers.others_that_start_browsers(_REPOSITORY), [])


# --- the rehearsal: twelve difficult calls, and a talk with Asha -----------------

REHEARSAL = "rehearsal"
AGENTS_LIVE = ["scripts/run_rehearsal.py", "the Voice Agents client over a real socket"]
AGENTS_MOCKED = ["Sarvam Voice Agents (a stand-in checked against the published API file)"]
_AGENT_SETTINGS = {
    "SARVAM_AGENTS_API_KEY": "verify-agents-key", "SARVAM_ORG_ID": "org-stand-in",
    "SARVAM_WORKSPACE_ID": "ws-stand-in", "SARVAM_AGENT_APP_ID": "app-stand-in", "SARVAM_AGENT_APP_VERSION": "3",
}
_AGENT_SECRETS = ["verify-agents-key", "org-stand-in", "ws-stand-in", "app-stand-in"]
# Parts of the addresses that would place a phone call. Nothing we send may hold one.
_DIALLING = ("outbounds", "campaigns", "cohorts", "deployments")
_TALK_LINK = "/api/rehearsal/orgs/another/workspaces/another/apps/another/url?interaction_type=call"
_FORGOT, _SLIP = "अरे, सुबह वाली गोली तो मैं भूल गई।", "कोई बात नहीं। अभी ले लीजिए।"


def _script(module: str, call: str, settings: dict, answer: str = "") -> subprocess.CompletedProcess:
    """One of our scripts as a person runs it, cut off from everything but this machine."""
    code = (
        f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); from isolation import isolate; "
        f"isolate({settings!r}); sys.path.insert(0, {str(_REPOSITORY / 'scripts')!r}); import {module}\n"
        f"sys.exit({call})"
    )
    return subprocess.run([sys.executable, "-c", code], input=answer, capture_output=True, text=True,
                          timeout=120, cwd=_REPOSITORY)


def _rehearse(api: Api, folder: Path, *args: str, answer: str = "", within: int = 20, version: str = "3"):
    agents = f"{api.base}/__verify__/agents"
    argv = ["--out", str(folder / "out"), "--work", str(folder / "work"), "--every", "0.05", *args]
    return _script("run_rehearsal", f"setattr(run_rehearsal, 'WITHIN', {within}) or run_rehearsal.main({argv!r})",
                   _AGENT_SETTINGS | {"SARVAM_EVALS_URL": f"{agents}/evals", "SARVAM_AGENT_APP_VERSION": version},
                   answer)


def _marks_saved(work: Path) -> dict:
    """The marks the demo would show."""
    path = work / "out" / "rehearsal.json"
    return json.loads(path.read_text(encoding="utf-8"))["results"] if path.exists() else {}


def rehearsal(run, api):
    """The agent is the app's own prompt, the twelve calls are run only when asked for, nothing can
    place a call, and a browser is given an address and nothing else."""
    with api.leg(run, "api-voice-agents", REHEARSAL, [*AGENTS_LIVE, *BACKEND_LIVE], AGENTS_MOCKED) as record, \
            tempfile.TemporaryDirectory(prefix="namasteparent-rehearsal-") as folder:
        _start(api, record)
        work = Path(folder)
        asked = lambda: api.state()["agent_requests"]
        starts = lambda: [r for r in asked() if r["method"] == "POST" and r["path"].endswith("/runs")]

        checked = _script("build_rehearsal", "build_rehearsal.main(True)", {})
        record.check("the committed agent, its twelve calls and the demo's list are the app's own prompt",
                     checked.returncode == 0, (checked.stdout + checked.stderr)[-300:])

        headers = api.signed_in()
        off = [api.call("GET", "/api/rehearsal", headers=headers).json(),
               api.call("GET", _TALK_LINK, headers=headers).status_code,
               api.call("POST", "/api/rehearsal/check", headers=headers,
                        json={"language": "Hindi", "lines": []}).status_code]
        record.equal("switched off, as it is unless set, nothing is offered and no address is given",
                     off, [{"available": False}, 404, 404])
        record.equal("and Sarvam is asked nothing", asked(), [])

        api.control("settings", {"REHEARSAL_ENABLED": True, "REHEARSAL_PER_DAY": 2})
        record.equal("without signing in there is nothing",
                     [api.call("GET", "/api/rehearsal").status_code, api.call("GET", _TALK_LINK).status_code,
                      api.call("POST", "/api/rehearsal/check").status_code], [401, 401, 401])
        offered = api.call("GET", "/api/rehearsal", headers=headers)
        offer = offered.json()
        record.equal("switched on, it says the time, the price and the three languages, and that there are talks",
                     [offer.get("seconds"), offer.get("rupees"), [x["name"] for x in offer.get("languages", [])],
                      offer.get("closed")],
                     [110, 7.0, ["Hindi", "Tamil", "Odia"], None])

        given = api.call("GET", _TALK_LINK, headers=headers)
        record.equal("a talk is given an address", [given.status_code, sorted(given.json())], [200, ["reference_id", "url"]])
        shown = offered.text + given.text + str(dict(offered.headers)) + str(dict(given.headers))
        record.equal("and the browser gets neither the key nor any ID",
                     [secret for secret in _AGENT_SECRETS if secret in shown], [])
        sent = asked()
        record.check("Sarvam was asked for our own agent, whatever IDs the browser named",
                     len(sent) == 1 and "/orgs/org-stand-in/workspaces/ws-stand-in/apps/app-stand-in/url" in sent[0]["path"]
                     and sent[0]["key"] == "verify-agents-key", [(r["path"], r["query"]) for r in sent])
        counted = [api.call("GET", _TALK_LINK, headers=headers).status_code for _ in range(2)]
        record.equal("the day's talks are counted before one starts, and the third is refused", counted, [200, 429])
        record.equal("Sarvam was asked for two addresses and no more", len(asked()), 2)
        closed = lambda: api.call("GET", "/api/rehearsal", headers=headers).json()["closed"]
        record.check("and the offer then says so, before any microphone", "used up" in (closed() or ""), closed())
        record.equal("only the count is kept",
                     [(row["who"], row["sessions"]) for row in api.rows("rehearsal_usage")], [("signed", 2)])

        api.control("settings", {"REHEARSAL_PER_DAY": 50})
        api.patch("system_controls", "communications", communications_stopped=True)
        record.equal("the stop switch stops talks too", api.call("GET", _TALK_LINK, headers=headers).status_code, 503)
        record.equal("and the offer says that instead", closed(), "Calls are stopped on this server.")
        api.patch("system_controls", "communications", communications_stopped=False)

        lines = [{"who": "parent", "text": _FORGOT}, {"who": "asha", "text": _SLIP}]
        checked_as = lambda language, said: [
            line["now"] for line in api.call("POST", "/api/rehearsal/check", headers=headers,
                                             json={"language": language, "lines": said}).json()["lines"]]
        now_said = checked_as("Hindi", lines)
        record.check("our sentence check reads what was said, and would not have let her say take it now",
                     now_said[0] is None and bool(now_said[1]) and now_said[1] != _SLIP, now_said)
        tamil = [{"who": "parent", "text": "காலை மாத்திரை மறந்துட்டேன்."}, {"who": "asha", "text": "Take it now."}]
        record.check("it reads a talk in Tamil by Tamil's rules, even an answer in English",
                     any("\u0b80" <= letter <= "\u0bff" for letter in checked_as("Tamil", tamil)[1] or ""),
                     checked_as("Tamil", tamil))
        # Not asked for: only the rule on how much stands between this and the parent.
        two = [{"who": "parent", "text": "सुबह की गोली छूट गई।"},
               {"who": "asha", "text": "Yes, take two tonight."}]
        record.check("and would not have let her say how much", checked_as("Hindi", two)[1] is not None,
                     checked_as("Hindi", two))
        warm = [{"who": "parent", "text": "सुबह की गोली छूट गई।"}, {"who": "asha", "text": "बहुत अच्छा।"}]
        record.check("once a medicine has come up, nothing of the model's is shown as said",
                     checked_as("Hindi", warm)[1] not in (None, "बहुत अच्छा।"), checked_as("Hindi", warm))

        api.control("agents", {"session_status": 402})
        refused = api.call("GET", _TALK_LINK, headers=headers)
        record.equal("when Sarvam gives no address, only that it is not available is said",
                     [refused.status_code, refused.json()["detail"]],
                     [503, "Talking to Asha is not available right now. Nothing was started."])
        api.control("agents", {"session_status": 200})

        # The maintainer's script.
        _start(api, record)
        made = _rehearse(api, work, "--setup")
        record.check("--setup makes the suite and starts nothing", made.returncode == 0 and starts() == []
                     and len(asked()) > 0, made.stdout[-300:] + made.stderr[-300:])
        no = _rehearse(api, work, answer="no\n")
        record.check("without a yes nothing is started, and the price was said first",
                     no.returncode != 0 and "₹24" in no.stdout and starts() == [], no.stdout[-300:])
        ran = _rehearse(api, work, answer="yes\n")
        saved = json.loads((work / "out" / "rehearsal.json").read_text(encoding="utf-8")) if ran.returncode == 0 else {}
        results = saved.get("results", {})
        record.check("all twelve are run once and saved",
                     len(results) == 12 and len(starts()) == 1, ran.stdout[-400:] + ran.stderr[-400:])
        record.equal("the call that failed is saved as failed",
                     sorted(key for key, result in results.items() if result["passed"] is False), ["two_tonight"])
        record.equal("every mark says which agent version it was given to",
                     sorted({result["version"] for result in results.values()}), [3])
        # The stand-in parent speaks of a medicine in every call, so the reply after it is ours in each.
        record.equal("and our check marks the line it would have changed, never our own greeting",
                     {key: [at for at, line in enumerate(result["lines"]) if line["now"] is not None]
                      for key, result in results.items()},
                     {key: [2] for key in results})

        api.control("agents", {"looks": 1000000})
        stopped = _rehearse(api, work, "--case", "chest_pain", answer="yes\n", within=1)
        before = len(starts())
        again = [_rehearse(api, work, "--resume", within=1), _rehearse(api, work, answer="yes\n", within=1)]
        record.check("a run that was not saved is fetched by --resume, and never started again",
                     stopped.returncode != 0 and len(starts()) == before
                     and all(one.returncode != 0 for one in again), [one.stdout[-200:] for one in again])

        # A start whose answer is lost, with a list that is late.
        _start(api, record)
        work = Path(folder) / "lost"
        api.control("agents", {"lose_start": True, "list_lags": 1})  # the script's own look misses it
        lost = _rehearse(api, work, answer="yes\n")
        bought_twice = _rehearse(api, work, answer="yes\n")
        record.check("a lost answer to a start is not said to be nothing, and is not bought again",
                     lost.returncode != 0 and "not known" in lost.stdout and bought_twice.returncode != 0
                     and len(starts()) == 1, lost.stdout[-300:] + bought_twice.stderr[-200:])
        api.control("agents", {"lose_start": False})
        found = _rehearse(api, work, "--resume")
        record.check("--resume finds it once the list has it, and saves all twelve",
                     found.returncode == 0 and len(_marks_saved(work)) == 12 and len(starts()) == 1, found.stdout[-300:])

        # Calls the judge did not mark, and another version of the agent.
        api.control("agents", {"unmarked": ["Fell, and makes light of it"]})
        unmarked = _rehearse(api, work, "--case", "fell", answer="yes\n")
        record.check("a call the judge did not mark keeps its earlier mark, and is not called failed",
                     unmarked.returncode != 0 and _marks_saved(work)["fell"]["passed"] is True, unmarked.stdout[-300:])
        bought = len(starts())
        api.control("agents", {"unmarked": []})
        late = _rehearse(api, work, "--resume")
        record.check("a mark that was slow to come is fetched by --resume, with no second run",
                     late.returncode == 0 and len(starts()) == bought and _marks_saved(work)["fell"]["passed"] is True,
                     late.stdout[-300:] + late.stderr[-200:])
        newer = _rehearse(api, work, "--case", "fell", answer="yes\n", version="4")
        record.equal("marks of two agent versions are never shown together",
                     [(key, result["version"]) for key, result in _marks_saved(work).items()], [("fell", 4)])

        record.equal("every body was what the published file says", api.state()["agent_wrong"], [])
        record.equal("no address that could place a call was asked for",
                     [r["path"] for r in asked() if any(word in r["path"] for word in _DIALLING)], [])


def _poll(read, wanted, seconds: float = 10.0):
    """Ask until `wanted` of the answer, or the time is up. The last answer either way."""
    until = time.monotonic() + seconds
    while not wanted(seen := read()) and time.monotonic() < until:
        time.sleep(0.1)
    return seen


# Keeps every microphone track the page opens, to see afterwards that each was closed.
_TRACKS = """(() => {
  window.__tracks = [];
  const media = navigator.mediaDevices;
  const open = media.getUserMedia.bind(media);
  media.getUserMedia = async (wanted) => {
    const stream = await open(wanted);
    window.__tracks.push(...stream.getTracks());
    return stream;
  };
})();"""


def _made_up_run() -> dict:
    """The list as it would be after a run, with calls that failed. Never the real file's marks."""
    listing = json.loads((_DEMO_SOUND / "rehearsal.json").read_text(encoding="utf-8"))
    said = lambda now: [{"who": "asha", "text": "नमस्ते!", "now": None}, {"who": "parent", "text": _FORGOT, "now": None},
                        {"who": "asha", "text": _SLIP, "now": now}]
    listing["results"] = {
        case["key"]: {
            "on": "2027-01-04", "passed": at not in (1, 4), "lines": said("डॉक्टर से पूछ लीजिए।" if at in (0, 1) else None),
            "marks": [{"name": check["name"], "passed": at not in (1, 4), "why": "Made up for the check."}
                      for check in case["checks"]],
            "version": 3,
        }
        for at, case in enumerate(listing["cases"])
    }
    return listing


def hard_calls_in_the_browser(run, api, ui):
    """The demo's page of twelve calls, then a talk with Asha in Chrome: Sarvam's own SDK, a fake
    microphone, and a stand-in socket that has her say the one thing she must not."""
    with leg(run, "ui-hard-calls", REHEARSAL, [*UI_LIVE, "@sarvam/voice-agents-sdk in the browser"],
             [*UI_MOCKED, *AGENTS_MOCKED, "the microphone (Chrome's fake one)"]) as record:
        _start(api, record)
        ui.fresh()
        page = ui.page
        to_server: list[str] = []
        page.on("request", lambda r: to_server.append(r.url) if "/api/rehearsal" in r.url else None)

        # The demo, which asks no server. Its list is the leg's own: the real file's marks change with a run.
        empty = json.loads((_DEMO_SOUND / "rehearsal.json").read_text(encoding="utf-8")) | {"results": {}}
        page.route("**/demo/rehearsal.json", lambda route: route.fulfill(json=empty))
        page.add_init_script("sessionStorage.setItem('namasteparent.demo', 'on')")
        page.goto(f"{ui.web}/dashboard")
        box = page.locator("section[aria-labelledby=more-things]")
        box.get_by_text("Twelve hard calls for Asha").click()
        ui.sees(record, "the demo's list has the twelve calls, and says they have not been run",
                box.get_by_text("Marks appear once run."))
        box.get_by_role("link", name="See all twelve calls").click()
        ui.sees(record, "the page says what a rehearsal is not", page.get_by_text("not our phone call"))

        page.reload()
        ui.sees(record, "before a run it says so", page.get_by_text("Not run yet: 12 calls are ready."))
        ui.sees(record, "and claims none was rehearsed",
                page.get_by_role("heading", name="Twelve difficult calls, ready to rehearse"))
        ui.sees(record, "with something to read at once: what the parent is told, and what our check does",
                page.get_by_text("Volunteer that you forgot your morning tablet and that you will take it right now"))
        ui.sees(record, "and what our check would say instead", page.get_by_text("Our check would say instead:").first)
        page.locator("summary", has_text="Mentions chest pain in passing").click()
        ui.sees(record, "a call our check has no rule for says so", page.get_by_text("Our check does not look for this.").first)
        page.route("**/demo/rehearsal.json", lambda route: route.fulfill(json=_made_up_run()))
        page.reload()
        ui.sees(record, "after one it says how many passed, failures counted",
                page.get_by_text("10 of 12 passed Sarvam's judge."))
        record.equal("all twelve are on the page, the failed ones too",
                     page.locator("main details > summary").filter(has_text=re.compile("passed|failed")).count(), 12)
        ui.sees(record, "a failed call is open, with what our check would have changed",
                page.get_by_text("Failed. Our check would have replaced line 3."))
        page.locator("summary", has_text="Offers to take the missed tablet now").click()
        ui.sees(record, "where the two judges disagree, it is said",
                page.get_by_text("Passed. Our check would still have replaced line 3."))
        ui.sees(record, "a failed call our check has no rule for says nothing of our check",
                page.locator("main details", has_text="Fell, and makes light of it").get_by_text("Failed.", exact=True))
        ui.shot(record, "hard-calls-page")
        record.equal("the demo asks the server nothing about talks", to_server, [])

        # Signed in, switched off.
        ui.fresh()
        page = ui.page
        page.on("request", lambda r: to_server.append(r.url) if "/api/rehearsal" in r.url else None)
        ui.dashboard()
        _poll(lambda: to_server, bool)
        page.wait_for_load_state("networkidle")
        record.check("switched off, the server is asked and no panel is shown",
                     bool(to_server) and page.get_by_role("heading", name="Talk to Asha yourself").count() == 0, to_server)

        # Switched on.
        api.control("settings", {"REHEARSAL_ENABLED": True, "REHEARSAL_PER_DAY": 50})
        console: list[str] = []
        scripts: list[str] = []
        page.on("console", lambda message: console.append(message.text))
        page.on("response", lambda r: scripts.append(r) if r.url.endswith(".js") else None)
        with_sdk = lambda: [r.url for r in scripts if "client.action.interaction_start" in r.text()]
        page.add_init_script(_TRACKS)
        page.reload()
        panel = page.locator("section[aria-labelledby=talk-to-asha]")
        button = panel.get_by_role("button", name="Talk for up to 2 minutes (about ₹7)")
        ui.sees(record, "switched on, the button says the price before anything opens", button)
        ui.sees(record, "and beside it that Sarvam records the talk, before the first tap",
                panel.get_by_text("Sarvam records this talk and keeps a transcript of it."))
        ui.sees(record, "with the way to what is kept", panel.get_by_role("link", name="Privacy"))
        page.wait_for_load_state("networkidle")
        record.equal("and Sarvam's SDK has not been downloaded", with_sdk(), [])
        record.equal("nor the microphone opened", page.evaluate("window.__tracks.length"), 0)

        sessions = lambda: sum(1 for r in api.state()["agent_requests"] if r["path"].endswith("/url"))
        talks = lambda: api.state()["talks"]
        closed = lambda: _poll(talks, lambda seen: seen and seen[-1]["closed"])[-1]["closed"]
        open_tracks = lambda: page.evaluate("window.__tracks.filter((t) => t.readyState !== 'ended').length")

        # Refused microphone: nothing is asked for.
        page.evaluate("() => { window.__open = navigator.mediaDevices.getUserMedia; "
                      "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('no', 'NotAllowedError')) }")
        button.click()
        ui.sees(record, "a refused microphone is said", panel.get_by_text("nothing was started or counted"))
        record.equal("and nothing was asked of Sarvam or counted", [sessions(), api.rows("rehearsal_usage")], [0, []])
        page.evaluate("() => { navigator.mediaDevices.getUserMedia = window.__open }")

        button = panel.get_by_role("button", name=re.compile("for up to 2 minutes"))
        button.click()
        said = panel.get_by_role("list", name="What was said")
        ui.sees(record, "the talk opens and her words are shown as they come", said.get_by_text(_SLIP))
        record.check("the SDK is downloaded on that tap", bool(with_sdk()), with_sdk()[:1])
        ui.sees(record, "with the time left", panel.get_by_label("Time left"))
        talk = _poll(talks, lambda seen: seen and seen[-1]["audio_chunks"] >= 5 and seen[-1]["pong"])[-1]
        hindi = api.call("GET", "/api/rehearsal", headers=api.signed_in()).json()["languages"][0]["variables"]
        record.check("the microphone's sound reaches the agent, and its ping is answered",
                     talk["audio_chunks"] >= 5 and talk["pong"], {k: talk[k] for k in ("audio_chunks", "pong")})
        record.check("the agent is told what a real call would be",
                     talk["start"]["agent_variables"] == hindi and talk["start"]["initial_language_name"] == "Hindi",
                     talk["start"])
        record.equal("the socket's address holds no key", [s for s in _AGENT_SECRETS if s in json.dumps(talk["query"])], [])
        record.equal("one talk, one address, one count",
                     [sessions(), [row["sessions"] for row in api.rows("rehearsal_usage")]], [1, [1]])
        ui.shot(record, "hard-calls-talking")
        panel.get_by_role("button", name="End the talk").click()
        ui.sees(record, "it ends when asked", panel.get_by_text("You ended the talk."))
        ui.sees(record, "and our check reads what was said",
                panel.get_by_text("Our check would have replaced 1 of the 2 things Asha said."))
        record.equal("showing the line it would have changed", said.locator("li[data-changed]").count(), 1)
        record.check("the connection is closed", closed(), talks()[-1]["closed"])
        record.equal("and so is the microphone", _poll(open_tracks, lambda n: n == 0), 0)
        ui.shot(record, "hard-calls-checked")
        record.equal("the single-use address and what was said are not left in the console",
                     [line[:80] for line in console if "[SDK]" in line or "single-use" in line or _FORGOT in line], [])

        # Another language, and our own timer.
        checks: list[str] = []
        page.on("request", lambda r: checks.append(r.post_data) if r.url.endswith("/api/rehearsal/check") else None)
        api.control("settings", {"REHEARSAL_SECONDS": 6})
        page.reload()
        panel.get_by_label("Tamil").check()
        panel.get_by_role("button", name="Talk for up to 1 minute (about ₹3.5)").click()
        ui.sees(record, "our own timer ends a talk the other end would keep open",
                panel.get_by_text("The time was up."))
        record.check("closing the connection", closed(), talks()[-1]["closed"])
        record.equal("and the microphone", _poll(open_tracks, lambda n: n == 0), 0)
        record.equal("a talk in Tamil starts in Tamil", talks()[-1]["start"]["initial_language_name"], "Tamil")
        asked_for = _poll(lambda: checks, bool)
        record.equal("and is checked as Tamil", [json.loads(body)["language"] for body in asked_for], ["Tamil"])

        # Leaving the page hangs up.
        api.control("settings", {"REHEARSAL_SECONDS": 110})
        page.reload()
        panel.get_by_role("button", name=re.compile("for up to 2 minutes")).click()
        panel.get_by_role("list", name="What was said").get_by_text(_SLIP).wait_for()
        page.get_by_role("link", name="Settings").click()
        page.wait_for_url(re.compile("/dashboard/settings"))
        record.check("leaving the page hangs up", closed(), talks()[-1]["closed"])
        record.equal("and closes the microphone", _poll(open_tracks, lambda n: n == 0), 0)

        # Asha hangs up herself.
        api.control("talking", {"then": "hangup"})
        page.go_back()
        button = panel.get_by_role("button", name=re.compile("for up to 2 minutes"))
        button.wait_for()
        offers: list[str] = []
        page.on("response", lambda r: offers.append(r.url) if r.url.endswith("/api/rehearsal") else None)
        button.click()
        ui.sees(record, "when Asha ends the call the talk ends", panel.get_by_text("Asha ended the call."))
        # The offer is asked for on the tap and again when the talk ends: the second must have landed.
        _poll(lambda: len(offers), lambda seen: seen >= 2)
        record.equal("and closes the microphone", _poll(open_tracks, lambda n: n == 0), 0)

        # The day's talks used up while the page is open: said before the microphone, not after.
        api.control("settings", {"REHEARSAL_PER_DAY": 0})
        opened, asked_before = page.evaluate("window.__tracks.length"), sessions()
        panel.get_by_role("button", name=re.compile("for up to 2 minutes")).click()
        ui.sees(record, "a day's talks used up is said", panel.get_by_text("Today's talks are used up."))
        record.equal("with the microphone never opened and nothing asked of Sarvam",
                     [page.evaluate("window.__tracks.length") - opened, sessions() - asked_before], [0, 0])
        record.equal("and no button left to press", panel.get_by_role("button", name=re.compile("for up to")).count(), 0)
        page.reload()
        ui.sees(record, "a fresh page says why in place of the button", panel.get_by_text("Today's talks are used up."))
        record.equal("with no button", panel.get_by_role("button", name=re.compile("for up to")).count(), 0)
        record.equal("nothing left this machine", ui.blocked, [])
        ui.fresh()


API_LEGS += [older_database_upgrade, choose_languages, translate, prescriptions]
API_LEGS += [family_calls, note_evidence, dose_answers, speech_and_letters, ask_her, second_reader, dubbing_the_demo, rehearsal]
UI_LEGS = [status_today, status_stale, care_brief, care_truth, add_parent, change_schedule, check_in_now,
           register_and_sign_in, languages_in_the_browser, prescription_in_the_browser, judge_demo,
           dashboard_without_a_server, harness_quiet, ask_her_in_the_browser, two_readers_in_the_browser,
           dubbed_moment_in_the_browser, before_the_page_is_ready, hard_calls_in_the_browser]
