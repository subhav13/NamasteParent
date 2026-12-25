"""Drive legs against a launched instance: the dashboard in a browser, the rest over HTTP."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

from proof import leg, now

SECRET = {"x-webhook-secret": "verify-webhook-secret"}
ZONES = [
    "Asia/Kolkata", "Asia/Dubai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland",
    "Pacific/Honolulu", "America/Los_Angeles", "America/New_York", "America/Sao_Paulo",
    "Europe/London", "Europe/Berlin",
]
BACKEND_LIVE = ["FastAPI routes", "call rules", "scheduler tick and timers"]
BACKEND_MOCKED = ["database (in memory)", "Piopiy dialler", "voice agent connection"]
UI_LIVE = ["Next.js dashboard in Chrome", *BACKEND_LIVE]
UI_MOCKED = ["Supabase sign-in", *BACKEND_MOCKED]
SHORT_RETRY = "12 minute retry delay shortened to 1 second"


def zone_near(hour: int) -> str:
    """A real time zone where it is about `hour` now, so the calling-hours rule stays on."""
    def distance(name):
        local = datetime.now(ZoneInfo(name))
        gap = abs(local.hour + local.minute / 60 - hour)
        return min(gap, 24 - gap)

    return min(ZONES, key=distance)


def ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


class Api:
    """HTTP to the launched backend. Every request of a leg is recorded with its latency."""

    def __init__(self, base: str, transcript: Path):
        self.client = httpx.Client(base_url=base, timeout=30)
        self.transcript = transcript
        self.record = None

    def call(self, method: str, path: str, **kwargs) -> httpx.Response:
        start = time.monotonic()
        response = self.client.request(method, path, **kwargs)
        entry = {"method": method, "path": path, "status": response.status_code,
                 "latency_ms": round((time.monotonic() - start) * 1000, 1)}
        if not path.startswith("/__verify__"):
            if self.record:
                self.record.data["http"].append(entry)
            with self.transcript.open("a") as out:
                body = "(token)" if "/auth/" in path else response.text[:600]
                out.write(json.dumps({"ts": now(), **entry, "response": body}) + "\n")
        return response

    def state(self) -> dict:
        return self.call("GET", "/__verify__/state").json()

    def rows(self, table: str) -> list[dict]:
        return self.state()["tables"].get(table, [])

    def dials(self) -> int:
        return len(self.state()["dials"])

    def seed(self, table: str, **row) -> dict:
        return self.call("POST", f"/__verify__/seed/{table}", json=row).json()

    def patch(self, table: str, row_id: str, **changes) -> None:
        self.call("PATCH", f"/__verify__/row/{table}/{row_id}", json=changes)

    def tick(self, times: int = 1) -> None:
        self.call("POST", "/__verify__/tick", json={"times": times})

    def restore(self) -> dict:
        return self.call("POST", "/__verify__/restore").json()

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
        row = {"user_id": "00000000-0000-4000-8000-000000000001", "name": "Asha",
               "child_name": "Ravi", "phone_number": "+919999900001", "daily_call_time": "09:00",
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


def _start(api: Api, record) -> None:
    api.record = None
    api.restore()
    api.record = record


# --- scheduler, retries and guardrails ---------------------------------------


def no_duplicate_calls(run, api):
    with leg(run, "api-no-duplicate-scheduled-calls", "local-scheduler-and-retries",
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
    with leg(run, "api-webhook-signature", "local-scheduler-and-retries",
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
    with leg(run, "api-no-answer-retry-cap", "local-scheduler-and-retries",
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
    with leg(run, "api-dropped-call-rung-once-more", "local-scheduler-and-retries",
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
    with leg(run, "api-manual-call-outside-hours", "add-family-and-schedule",
             BACKEND_LIVE, ["Supabase sign-in", *BACKEND_MOCKED]) as record:
        _start(api, record)
        token = api.call("POST", "/auth/v1/token", json={}).json()["access_token"]
        parent = api.parent(hour=3)
        record.data["db_before"] = api.snapshot()
        response = api.call("POST", f"/api/calls/trigger/{parent['id']}",
                            headers={"Authorization": f"Bearer {token}"}, json={"is_ad_hoc": True})
        record.equal("refused", response.status_code, 400)
        record.check("says the parent's local time", "right now" in response.text, response.text[:200])
        record.equal("nothing dialled", api.dials(), 0)
        record.equal("allowance untouched", api.rows("parents")[0]["ad_hoc_calls_remaining"], 5)
        record.data["db_after"] = api.snapshot()


API_LEGS = [no_duplicate_calls, webhook_signature, no_answer_retry_cap, dropped_call_limit,
            manual_call_outside_hours]


# --- the dashboard -----------------------------------------------------------


class Browser:
    def __init__(self, playwright, web: str, run: Path):
        self.web, self.run, self.blocked = web, run, []
        try:
            self.browser = playwright.chromium.launch(headless=True)
        except Exception:  # no bundled Chromium: use an installed Chrome
            self.browser = playwright.chromium.launch(channel="chrome", headless=True)
        context = self.browser.new_context(viewport={"width": 1280, "height": 900})
        context.route("**/*", self._guard)
        self.page = context.new_page()
        self.page.set_default_timeout(30_000)

    def _guard(self, route):
        """The dashboard may talk to this machine only."""
        host = urlparse(route.request.url).hostname
        if host in ("127.0.0.1", "localhost"):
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
            email.fill("verify@example.com")
            page.get_by_label("Password").fill("verification-only")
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
        parent = api.parent()
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(hours=2),
                 summary="Asha had poha and sounded cheerful.",
                 extracted_data={"vitality_score": 100, "mood": "good", "breakfast_items": ["poha"]})
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        region = ui.open_parent("Asha")
        ui.sees(record, "status is green", region.get_by_role("heading", name="Latest check-in"))
        ui.sees(record, "says when", region.get_by_text(re.compile(r"Check-in: (Today|Yesterday)")))
        ui.sees(record, "suggests something to ask", region.get_by_text("Ask about the poha."))
        href = region.get_by_role("link", name="Call Asha yourself").get_attribute("href")
        record.equal("own-call link dials the parent", href, "tel:+919999900001")
        ui.shot(record, "dashboard-status")
        record.data["db_after"] = api.snapshot()


def status_stale(run, api, ui):
    with leg(run, "ui-dashboard-stale-status", "dashboard-family-status", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
        parent = api.parent()
        api.seed("call_logs", parent_id=parent["id"], status="completed", created_at=ago(days=6, hours=1),
                 extracted_data={"vitality_score": 100})
        api.seed("call_logs", parent_id=parent["id"], status="failed", created_at=ago(hours=1),
                 failure_reason="not_answered", summary="Call was not answered.")
        record.data["db_before"] = api.snapshot()
        ui.dashboard()
        region = ui.open_parent("Asha")
        ui.sees(record, "no longer green", region.get_by_role("heading", name="No recent check-in"))
        ui.sees(record, "says how long", region.get_by_text("The last check-in was 6 days ago."))
        ui.sees(record, "says today's did not reach them",
                region.get_by_text("The latest check-in did not reach them."))
        record.equal("no green heading", region.get_by_role("heading", name="Latest check-in").count(), 0)
        ui.shot(record, "dashboard-stale")
        record.data["db_after"] = api.snapshot()


def add_parent(run, api, ui):
    with leg(run, "ui-add-parent", "add-family-and-schedule", UI_LIVE, UI_MOCKED) as record:
        _start(api, record)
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


UI_LEGS = [status_today, status_stale, add_parent, change_schedule, check_in_now]
