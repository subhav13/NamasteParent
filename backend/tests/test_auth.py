"""Accounts and sign-in."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlite_db import db_error

from app import accounts
from app.security import passwords, tokens
from app.services import auth_service
from app.startup import validate_startup
from config import settings
from conftest import USER_ID
from main import app

EMAIL, PASSWORD = "asha.child@example.com", "a long enough password"
# What answers without a user's token. Everything else under /api must not.
OPEN_ROUTES = {
    ("post", "/api/auth/register"),
    ("post", "/api/auth/login"),
    ("post", "/api/calls/status-callback"),  # the provider's webhook, with its own secret
}


@pytest.fixture(autouse=True)
def fresh_limiter():
    auth_service.limiter.reset()


@pytest.fixture
def anonymous(backend):
    return TestClient(app)


def register(client, email=EMAIL, password=PASSWORD, **extra):
    return client.post("/api/auth/register", json={"email": email, "password": password, **extra})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def me(client, token):
    return client.get("/api/auth/me", headers=bearer(token))


def test_register_sign_in_and_use_the_token(anonymous, db):
    created = register(anonymous, email="  Asha.Child@Example.com ", name="Ravi")
    assert created.status_code == 201 and created.json()["token_type"] == "bearer"
    user = created.json()["user"]
    assert user["email"] == EMAIL and user["name"] == "Ravi"

    token = login(anonymous, email="ASHA.CHILD@example.com").json()["access_token"]
    assert me(anonymous, token).json() == user
    assert anonymous.get("/api/user/profile", headers=bearer(token)).json()["id"] == user["id"]
    assert anonymous.get("/api/parents", headers=bearer(token)).json() == []

    stored = db.row("user_credentials", user["id"])["password_hash"]
    assert stored.startswith("scrypt$16384$8$5$") and PASSWORD not in stored
    assert register(anonymous).status_code == 409
    assert len(db.rows("users")) == 3


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "password": PASSWORD},
        {"email": EMAIL, "password": "short"},
        {"email": EMAIL, "password": "x" * 129},
        {"email": EMAIL},
    ],
)
def test_unusable_registrations(anonymous, db, body):
    assert anonymous.post("/api/auth/register", json=body).status_code == 422
    assert len(db.rows("users")) == 2


@pytest.mark.parametrize(
    "app_env,flag,status",
    [
        ("development", None, 201),
        ("production", None, 403),
        ("production", True, 201),
        ("development", False, 403),
    ],
)
def test_when_sign_up_is_open(anonymous, db, monkeypatch, app_env, flag, status):
    monkeypatch.setattr(settings, "APP_ENV", app_env)
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", flag)
    assert register(anonymous).status_code == status
    assert len(db.rows("users")) == (3 if status == 201 else 2)


def test_an_empty_setting_means_the_default(monkeypatch):
    from config import Settings

    monkeypatch.setenv("ALLOW_REGISTRATION", "")
    assert Settings().registration_open
    monkeypatch.setenv("APP_ENV", "production")
    assert not Settings().registration_open


def test_wrong_password_and_unknown_email_look_the_same(anonymous):
    register(anonymous)
    wrong = login(anonymous, password="not the password")
    unknown = login(anonymous, email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_guessing_is_locked_out_for_a_while(anonymous, monkeypatch):
    register(anonymous)
    now = [1000.0]
    monkeypatch.setattr(auth_service.limiter, "clock", lambda: now[0])
    for _ in range(auth_service.MAX_ATTEMPTS):
        assert login(anonymous, password="guess").status_code == 401
    assert login(anonymous).status_code == 429  # even with the right password
    assert login(anonymous, email="other@example.com").status_code == 401
    now[0] += auth_service.WINDOW_SECONDS
    assert login(anonymous).status_code == 200


def test_a_right_password_clears_the_count(anonymous):
    register(anonymous)
    for _ in range(2):
        for _ in range(auth_service.MAX_ATTEMPTS - 1):
            login(anonymous, password="guess")
        assert login(anonymous).status_code == 200


def test_the_limiter_forgets_old_emails_first(monkeypatch):
    monkeypatch.setattr(auth_service, "MAX_TRACKED", 3)
    limiter = auth_service.LoginLimiter()
    for email in "abcde":
        limiter.attempt(email)
    assert list(limiter._attempts) == ["c", "d", "e"]


def forged(secret=None, algorithm="HS256", **changes):
    now = datetime.now(timezone.utc)
    claims = {
        "sub": USER_ID,
        "ver": 0,
        "iss": "namasteparent",
        "iat": now,
        "exp": now + timedelta(hours=1),
    } | changes
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, secret or settings.JWT_SECRET, algorithm=algorithm)


def tampered(token):
    """The same claims with a signature that is certainly another one. The first character is
    changed: the last one holds two spare bits, so changing the end can leave the signature as
    it was."""
    claims, signature = token.rsplit(".", 1)
    return f"{claims}.{'B' if signature[0] == 'A' else 'A'}{signature[1:]}"


@pytest.mark.parametrize(
    "token",
    [
        lambda: "not-a-token",
        lambda: tokens.issue(USER_ID, 0, now=datetime.now(timezone.utc) - timedelta(days=8)),
        lambda: forged(secret="another-secret-of-at-least-32-characters"),
        lambda: jwt.encode({"sub": USER_ID, "ver": 0}, None, algorithm="none"),
        lambda: forged(algorithm="HS384"),
        lambda: forged(iss="someone-else"),
        lambda: forged(exp=None),
        lambda: forged(ver=None),
        lambda: forged(ver=1),
        lambda: forged(sub="nobody"),
        lambda: tampered(tokens.issue(USER_ID, 0)),
    ],
)
def test_tokens_that_are_refused(client, token):
    assert me(client, forged()).status_code == 200  # the forger itself works
    assert me(client, token()).status_code == 401


@pytest.mark.parametrize("header", [None, "Basic abc", "Bearer ", "Bearer"])
def test_a_missing_or_odd_header_is_refused(anonymous, header):
    headers = {"Authorization": header} if header else {}
    assert anonymous.get("/api/auth/me", headers=headers).status_code == 401


def test_every_other_route_needs_a_token(anonymous, monkeypatch):
    monkeypatch.setattr(settings, "PIOPIY_WEBHOOK_SECRET", "hook-secret")
    checked = set()
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        for method in operations:
            if (method, path) in OPEN_ROUTES:
                continue
            url = path.replace("{parent_id}", "x").replace("{log_id}", "y")
            response = anonymous.request(method.upper(), url)
            assert response.status_code == 401, (method, path, response.status_code)
            checked.add((method, path))
    assert len(checked) > 15


def test_a_new_password_signs_the_old_tokens_out(anonymous, db):
    old = register(anonymous).json()["access_token"]
    assert accounts.set_password(EMAIL.upper(), "a brand new password") == "updated"
    assert me(anonymous, old).status_code == 401
    assert login(anonymous).status_code == 401
    token = login(anonymous, password="a brand new password").json()["access_token"]
    assert me(anonymous, token).status_code == 200


def test_the_command_creates_accounts_when_sign_up_is_closed(anonymous, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    assert accounts.set_password(EMAIL, PASSWORD) == "created"
    assert login(anonymous).status_code == 200
    for email, password in (("nope", PASSWORD), (EMAIL, "short")):
        with pytest.raises(ValueError):
            accounts.set_password(email, password)


def test_a_removed_account_stops_working(anonymous, db):
    token = register(anonymous).json()["access_token"]
    user_id = me(anonymous, token).json()["id"]
    db.row("users", user_id)["deleted_at"] = "2030-01-01T00:00:00+00:00"
    assert me(anonymous, token).status_code == 401
    assert login(anonymous).status_code == 401
    db.row("users", user_id)["deleted_at"] = None
    assert anonymous.delete("/api/user/account", headers=bearer(token)).status_code == 204
    assert me(anonymous, token).status_code == 401
    assert login(anonymous).status_code == 401


def test_a_database_outage_is_not_a_bad_token(anonymous, client, db):
    outage = db_error(None, "unreachable")
    db.fail("users", "select", outage, times=3)
    assert client.get("/api/user/profile").status_code == 503
    assert login(anonymous).status_code == 503
    db.fail("users", "insert", outage)
    real_batch = db.batch

    def broken(statements):
        raise outage

    db.batch = broken
    assert register(anonymous).status_code == 503
    db.batch = real_batch


def test_a_bad_stored_hash_is_just_a_wrong_password():
    good = passwords.hash_password_sync(PASSWORD)
    assert passwords.verify_password_sync(PASSWORD, good)
    assert good != passwords.hash_password_sync(PASSWORD)  # salted
    huge = good.replace("$16384$", f"${2**30}$")
    for stored in ("", "unused", "scrypt$1$2", good.replace("scrypt", "md5"), huge):
        assert not passwords.verify_password_sync(PASSWORD, stored)
    assert not passwords.verify_password_sync(PASSWORD, passwords.NO_ACCOUNT)


@pytest.mark.parametrize("secret", ["", "too-short", "the-cron-secret-that-is-32-characters-long"])
def test_startup_needs_its_own_signing_secret(monkeypatch, voice, secret):
    monkeypatch.setattr(settings, "CRON_SECRET", "the-cron-secret-that-is-32-characters-long")
    monkeypatch.setattr(settings, "JWT_SECRET", secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET") as error:
        validate_startup()
    assert not secret or secret not in str(error.value)
