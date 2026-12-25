import httpx
import pytest

from app.routers import parents as parents_router
from app.utils.scheduling import parse_iso
from config import settings
from conftest import OTHER_USER_ID

NEW_PARENT = {
    "name": "Asha",
    "phone_number": "+919999900011",
    "child_name": "Ravi",
    "daily_call_time": "09:00",
    "consent_confirmed": True,
}
RECORDING = "https://api.piopiy.com/play/org/a.mp3"


def create(client, **changes):
    return client.post("/api/parents", json=NEW_PARENT | changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"consent_confirmed": False},
        {"consent_confirmed": None},
        {"phone_number": "99999"},
        {"daily_call_time": "06:30"},
        {"timezone": "Not/AZone"},
        {"medical_context": "x" * 2001},
    ],
)
def test_create_validation(client, changes):
    assert create(client, **changes).status_code == 422


def test_create_records_consent(client, backend):
    response = create(client)
    assert response.status_code == 201
    body = response.json()
    assert body["verification_status"] == "verified" and body["consent_confirmed_at"]
    assert body["child_name"] == "Ravi" and body["next_call_at"]
    assert body["allow_audio_recording"] is None
    assert create(client).status_code == 409


def test_parent_limit(client, add_parent):
    for _ in range(4):
        add_parent()
    response = create(client)
    assert response.status_code == 400
    assert response.json()["detail"] == "You can add up to 4 parents."


@pytest.mark.parametrize(
    "method,path",
    [
        ("put", ""),
        ("delete", ""),
        ("post", "/unpause"),
        ("get", "/logs"),
        ("get", "/trends"),
        ("get", "/trends/mini"),
        ("get", "/recordings/x"),
        ("delete", "/recordings/x"),
    ],
)
def test_ownership(client, add_parent, method, path):
    other = add_parent(user_id=OTHER_USER_ID)
    options = {"json": {}} if method == "put" else {}
    response = client.request(method, f"/api/parents/{other['id']}{path}", **options)
    assert response.status_code == 403


def test_list_and_delete(client, add_parent, add_log):
    parent = add_parent()
    add_parent(user_id=OTHER_USER_ID)
    add_log(parent, created_at="2030-01-01T00:00:00+00:00")
    latest = add_log(parent, created_at="2030-01-02T00:00:00+00:00", recording_url=RECORDING)
    rows = client.get("/api/parents").json()
    assert [r["id"] for r in rows] == [parent["id"]]
    assert rows[0]["call_logs"][0]["recording_url"].endswith(f"/recordings/{latest['id']}")
    assert rows[0]["parent_dynamic_memory"]["rolling_short_term_context"] == ""
    assert client.delete(f"/api/parents/{parent['id']}").status_code == 204
    assert client.get("/api/parents").json() == []
    assert client.get(f"/api/parents/{parent['id']}/logs").status_code == 404


def test_reschedule_quota_and_chain_cancellation(client, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, status="failed")
    put = lambda **body: client.put(f"/api/parents/{parent['id']}", json=body)  # noqa: E731
    assert put(daily_call_time="09:00", medical_context="BP").status_code == 200
    assert parent["reschedule_count_this_week"] == 0
    for hour in (10, 11, 12):
        assert put(daily_call_time=f"{hour}:00").status_code == 200
    assert log["extracted_data"]["retry_chain_cancelled"] is True
    assert put(daily_call_time="13:00").status_code == 429
    assert parent["daily_call_time"] == "12:00"


def test_reschedule_after_a_completed_call_waits_until_tomorrow(client, add_parent, add_log):
    from app.utils.scheduling import to_local, utc_now

    parent = add_parent()
    add_log(parent, status="completed")
    client.put(f"/api/parents/{parent['id']}", json={"daily_call_time": "23:59"})
    next_call = client.get("/api/parents").json()[0]["next_call_at"]
    today = to_local(utc_now(), "Asia/Kolkata").date().isoformat()
    assert not next_call.startswith(today)


def test_new_number_needs_fresh_consent(client, add_parent):
    parent = add_parent(allow_audio_recording=True)
    url = f"/api/parents/{parent['id']}"
    body = {"phone_number": "+919999900022"}
    assert client.put(url, json=body).status_code == 400
    assert client.put(url, json=body | {"consent_confirmed": True}).status_code == 200
    assert parent["allow_audio_recording"] is None and parent["consent_confirmed_at"]


def test_pause_and_unpause(client, add_parent):
    parent = add_parent()
    url = f"/api/parents/{parent['id']}"
    until = "2030-05-01T00:00:00+00:00"
    assert client.post(f"{url}/pause", json={"paused_until": until}).status_code == 200
    assert parse_iso(parent["paused_until"]) == parse_iso(until)
    assert client.post(f"{url}/unpause").status_code == 200
    assert parent["paused_until"] is None and parent["next_call_at"]


def test_logs_are_flattened(client, add_parent, add_log):
    parent = add_parent()
    add_log(
        parent,
        status="completed",
        is_ad_hoc=True,
        recording_url=RECORDING,
        extracted_data={"mood": "Good", "concerns": ["knee"], "sleep": None},
    )
    entry = client.get(f"/api/parents/{parent['id']}/logs").json()[0]
    assert (entry["mood"], entry["concerns"], entry["is_ad_hoc"]) == ("Good", ["knee"], True)
    assert entry["recording_url"].startswith(f"/api/parents/{parent['id']}/recordings/")


def test_trends(client, backend, add_parent):
    parent = add_parent()
    for day in ("2030-01-01", "2030-01-02"):
        backend.db.add(
            "parent_daily_metrics",
            {"parent_id": parent["id"], "date": day, "raw_report": {"medicine_status": "taken"}},
        )
    mini = client.get(f"/api/parents/{parent['id']}/trends/mini?days=7").json()
    assert [d["date"] for d in mini] == ["2030-01-01", "2030-01-02"]
    assert "Medicine taken" in mini[0]["known_today"]
    assert len(client.get(f"/api/parents/{parent['id']}/trends?days=1").json()) == 1


@pytest.fixture
def upstream(monkeypatch):
    """Fake recording host. Returns the requests made and a settable status."""
    monkeypatch.setattr(settings, "PIOPIY_API_TOKEN", "test-token")
    state = {"status": 200, "requests": []}
    real = httpx.AsyncClient

    def handler(request):
        state["requests"].append(request)
        return httpx.Response(state["status"], content=b"audio")

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        parents_router.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw)
    )
    return state


def test_recording_proxy(client, upstream, add_parent, add_log):
    parent = add_parent()
    log = add_log(parent, recording_url=RECORDING)
    url = f"/api/parents/{parent['id']}/recordings/{log['id']}"
    response = client.get(url)
    assert response.content == b"audio"
    assert upstream["requests"][0].headers["authorization"] == "Bearer test-token"
    upstream["status"] = 404
    assert client.get(url).status_code == 502


@pytest.mark.parametrize(
    "bad",
    [
        "http://api.piopiy.com/a.mp3",
        "https://api.piopiy.com.example.com/a.mp3",
        "https://evilpiopiy.com/a.mp3",
        "https://api.piopiy.com@example.com/a.mp3",
        "https://example.com\\@api.piopiy.com/a.mp3",
        "https://127.0.0.1/a.mp3",
    ],
)
def test_recording_proxy_refuses_other_hosts(client, upstream, add_parent, add_log, bad):
    parent = add_parent()
    log = add_log(parent, recording_url=bad)
    assert client.get(f"/api/parents/{parent['id']}/recordings/{log['id']}").status_code == 502
    assert upstream["requests"] == []


def test_recording_cannot_be_read_across_parents(client, upstream, add_parent, add_log):
    mine = add_parent()
    theirs = add_log(add_parent(user_id=OTHER_USER_ID), recording_url=RECORDING)
    assert client.get(f"/api/parents/{mine['id']}/recordings/{theirs['id']}").status_code == 404
    log = add_log(mine, recording_url=RECORDING)
    query = f"/api/parents/{mine['id']}/recordings/{log['id']}?token=abc"
    assert client.get(query).status_code == 200  # the query token is ignored, not used


def test_delete_recording(client, add_parent, add_log, monkeypatch):
    outcome = [False, True]
    monkeypatch.setattr(parents_router, "delete_recording", lambda url: outcome.pop(0))
    parent = add_parent()
    log = add_log(parent, recording_url=RECORDING)
    url = f"/api/parents/{parent['id']}/recordings/{log['id']}"
    assert client.delete(url).status_code == 502 and log["recording_url"]
    assert client.delete(url).status_code == 200 and log["recording_url"] is None


def test_a_parent_keeps_the_language_they_are_called_in(client, backend):
    body = create(client, language="ta-IN").json()
    assert body["language"] == "ta-IN"
    assert backend.db.row("parents", body["id"])["language"] == "ta-IN"
    assert client.get("/api/parents").json()[0]["language"] == "ta-IN"


def test_a_parent_without_a_language_follows_the_server(client, backend, monkeypatch):
    body = create(client).json()
    assert body["language"] == "hi-IN"
    assert backend.db.row("parents", body["id"])["language"] is None
    monkeypatch.setattr(settings, "SARVAM_LANGUAGE", "bn-IN")
    assert client.get("/api/parents").json()[0]["language"] == "bn-IN"


@pytest.mark.parametrize("code", ["en-IN", "fr-FR", "or-IN", "ta", ""])
def test_a_language_without_calls_is_refused(client, add_parent, code):
    assert create(client, language=code).status_code == 422
    parent = add_parent()
    assert client.put(f"/api/parents/{parent['id']}", json={"language": code}).status_code == 422


def test_changing_the_language_is_not_a_schedule_change(client, add_parent):
    parent = add_parent(next_call_at="2030-01-01T00:00:00+00:00")
    before = parent["next_call_at"]
    response = client.put(f"/api/parents/{parent['id']}", json={"language": "od-IN"})
    assert response.json()["language"] == "od-IN"
    assert parent["reschedule_count_this_week"] == 0 and parent["next_call_at"] == before


def test_reading_language(client):
    def patch(**body):
        return client.patch("/api/user/profile", json=body)

    assert client.get("/api/user/profile").json()["reading_language"] == "en-IN"
    assert patch(reading_language="mr-IN").json()["reading_language"] == "mr-IN"
    assert patch(reading_language="fr-FR").status_code == 422
    assert patch(name="Ravi").json()["reading_language"] == "mr-IN"
    assert patch(reading_language=None).json()["reading_language"] == "en-IN"


def test_profile_and_account_deletion(client, backend, add_parent):
    add_parent()
    patch = client.patch("/api/user/profile", json={"name": "Ravi", "age": 40})
    assert patch.json()["name"] == "Ravi"
    assert client.get("/api/user/profile").json()["age"] == 40
    assert client.delete("/api/user/account").status_code == 204
    # The user goes, and takes parents, calls and notes along.
    assert [row["id"] for row in backend.db.rows("users")] == ["user-2"]
    for table in ("parents", "call_logs", "parent_dynamic_memory", "parent_daily_metrics"):
        assert backend.db.rows(table) == [], table
