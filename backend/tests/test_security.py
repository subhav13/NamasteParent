import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import dependencies
from app.services.communications_guard import get_communications_status_sync
from app.startup import validate_startup
from config import settings

SECRET = {"x-webhook-secret": "hook-secret"}
CRON = {"X-Cron-Secret": "test-cron-secret"}


def test_startup_rejects_another_environments_agent(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ID", "agent-a")
    monkeypatch.setattr(settings, "EXPECTED_AGENT_ID", "agent-b")
    with pytest.raises(RuntimeError) as error:
        validate_startup()
    assert "agent-a" not in str(error.value) and "agent-b" not in str(error.value)


def test_startup_production_requirements(monkeypatch, voice):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "VOICE_AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "SCHEDULER_BACKEND", "cloud_tasks")
    with pytest.raises(RuntimeError) as error:
        validate_startup()
    for name in ("PIOPIY_WEBHOOK_SECRET", "EXPECTED_AGENT_ID", "GCP_PROJECT_ID",
                 "SERVICE_ACCOUNT_EMAIL", "GCP_OIDC_AUDIENCE"):
        assert name in str(error.value)


def test_startup_runs_voice_validation(monkeypatch, voice):
    import sys

    def reject():
        raise RuntimeError("bad voice config")

    monkeypatch.setattr(settings, "VOICE_AGENT_ENABLED", True)
    monkeypatch.setattr(sys.modules["app.voice.agent"], "validate_voice_config", reject)
    with pytest.raises(RuntimeError, match="bad voice config"):
        validate_startup()


def test_webhook_authentication_and_size(client, monkeypatch):
    post = lambda **kw: client.post("/api/calls/status-callback", **kw)  # noqa: E731
    monkeypatch.setattr(settings, "PIOPIY_WEBHOOK_SECRET", "hook-secret")
    assert post(json={"status": "failed"}).status_code == 403
    assert post(json={"status": "failed"}, headers={"x-webhook-secret": "no"}).status_code == 403
    assert post(json={"status": "failed"}, headers=SECRET).status_code == 200
    assert post(content=b"x" * (256 * 1024 + 1), headers=SECRET).status_code == 413
    chunked = (b"x" * 100_000 for _ in range(3))
    assert post(content=chunked, headers=SECRET).status_code == 413
    assert post(content=b"not json", headers=SECRET).status_code == 422


def test_webhook_without_secret_is_development_only(client, monkeypatch):
    body = json.dumps({"status": "failed"})
    assert client.post("/api/calls/status-callback", content=body).status_code == 200
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert client.post("/api/calls/status-callback", content=body).status_code == 403


def test_workers_need_the_cron_secret_locally(client):
    body = {"call_log_id": "missing"}
    assert client.post("/api/calls/monitor-timeout", json=body).status_code == 401
    response = client.post("/api/calls/monitor-timeout", json=body, headers=CRON)
    assert response.json() == {"status": "not_found"}


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_cloud_tasks_requires_the_service_account(client, monkeypatch, app_env):
    monkeypatch.setattr(settings, "APP_ENV", app_env)
    monkeypatch.setattr(settings, "SCHEDULER_BACKEND", "cloud_tasks")
    monkeypatch.setattr(settings, "SERVICE_ACCOUNT_EMAIL", "tasks@example.com")
    claim = {"email": "other@example.com"}
    monkeypatch.setattr(dependencies.id_token, "verify_oauth2_token", lambda *a: claim)
    post = lambda headers: client.post(  # noqa: E731
        "/api/calls/monitor-timeout", json={"call_log_id": "x"}, headers=headers
    )
    assert post(CRON).status_code == 401
    assert post({"Authorization": "Bearer token"}).status_code == 401
    claim["email"] = "tasks@example.com"
    assert post({"Authorization": "Bearer token"}).status_code == 200


def test_cron_endpoints_need_the_secret(client, add_parent):
    parent = add_parent(ad_hoc_calls_remaining=1)
    for path in ("/api/cron/monthly-reset", "/api/cron/trigger-daily-calls"):
        assert client.post(path).status_code == 401
        assert client.post(path, headers={"X-Cron-Secret": "wrong"}).status_code == 401
    assert client.post("/api/cron/monthly-reset", headers=CRON).json()["reset_count"] == 1
    assert parent["ad_hoc_calls_remaining"] == 5


@pytest.mark.asyncio
async def test_auth_rejects_bad_tokens_and_deleted_users(db, monkeypatch):
    user = SimpleNamespace(user=SimpleNamespace(id="user-1"))
    monkeypatch.setattr(dependencies, "_fetch_auth_user", lambda token: user)
    assert await dependencies.get_current_user_id("Bearer good") == "user-1"
    for header in (None, "Basic abc", "Bearer "):
        with pytest.raises(HTTPException) as error:
            await dependencies.get_current_user_id(header)
        assert error.value.status_code == 401
    db.row("users", "user-1")["deleted_at"] = "2030-01-01T00:00:00+00:00"
    with pytest.raises(HTTPException) as error:
        await dependencies.get_current_user_id("Bearer good")
    assert error.value.status_code == 401


def test_health(client):
    assert client.get("/health").json() == {
        "status": "ok",
        "voice_provider": "sarvam",
        "voice_agent_connected": True,
        "scheduler_backend": "local",
    }


def test_lifespan_without_voice(db, voice, monkeypatch):
    monkeypatch.setattr(settings, "VOICE_AGENT_ENABLED", False)
    from main import app

    with TestClient(app) as running:
        assert running.get("/health").status_code == 200


def test_communications_guard(db, monkeypatch):
    assert not get_communications_status_sync().stopped
    db.row("system_controls", "communications")["communications_stopped"] = True
    assert get_communications_status_sync().stopped

    db.tables["system_controls"] = []
    assert not get_communications_status_sync().stopped  # development, no credentials
    for name in ("PIOPIY_API_TOKEN", "AGENT_ID", "PIOPIY_CALLER_ID"):
        monkeypatch.setattr(settings, name, "set")
    assert get_communications_status_sync().stopped  # live credentials
    monkeypatch.setattr(settings, "PIOPIY_API_TOKEN", None)
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert get_communications_status_sync().stopped

    monkeypatch.setattr(settings, "GLOBAL_COMMUNICATIONS_STOP", True)
    assert get_communications_status_sync().source == "environment"
