"""Hermetic test setup: no .env file, no real credentials, no network."""

import os
import shutil
import socket
import sqlite3
import sys
import types
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_settings import DotEnvSettingsSource

# The voice library downloads NLTK's sentence tokenizer on import if it cannot find it. An empty
# set of its parameters is enough here, and keeps tests offline and the same on every machine.
# An environment variable, set before NLTK is imported, so child processes get it too.
os.environ["NLTK_DATA"] = str(Path(__file__).parent / "fixtures" / "nltk_data")

# Must happen before `config` is imported anywhere.
DotEnvSettingsSource._read_env_files = lambda self: {}
DUMMY_ENV = {
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_SECRET_KEY": "test-secret-key",
    "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
    "CRON_SECRET": "test-cron-secret",
}
os.environ.update(DUMMY_ENV)

import config  # noqa: E402

for _name in config.Settings.model_fields:
    os.environ.pop(_name, None)
os.environ.update(DUMMY_ENV)
config.settings.__dict__.update(config.Settings().__dict__)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", None}
_connect = socket.socket.connect
_getaddrinfo = socket.getaddrinfo


def _guarded_connect(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in _LOCAL_HOSTS:
        raise RuntimeError("Tests must not use the network.")
    return _connect(sock, address)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if host not in _LOCAL_HOSTS:
        raise RuntimeError("Tests must not use the network.")
    return _getaddrinfo(host, *args, **kwargs)


socket.socket.connect = _guarded_connect
socket.getaddrinfo = _guarded_getaddrinfo

USER_ID = "user-1"
OTHER_USER_ID = "user-2"


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    from app import database

    monkeypatch.setattr(database, "RETRY_DELAY_SECONDS", 0)


# The whole suite can run through the D1 client, against a local stand-in for Cloudflare.
BACKEND = os.environ.get("TEST_DB_BACKEND", "sqlite")


@pytest.fixture(scope="session")
def empty_database(tmp_path_factory):
    """The schema, applied once; each test gets a copy."""
    from app.db.backends import SQLiteBackend

    path = tmp_path_factory.mktemp("schema") / "empty.db"
    SQLiteBackend(path).apply_schema()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


@pytest.fixture(scope="session")
def d1_stand_in():
    from d1_server import D1StandIn

    server = D1StandIn().start()
    yield server
    server.stop()


@pytest.fixture
def db_backend(tmp_path, empty_database, request, monkeypatch):
    """A fresh database, reached the way TEST_DB_BACKEND says."""
    from app.db import backends

    path = tmp_path / "test.db"
    shutil.copy(empty_database, path)
    if BACKEND == "sqlite":
        yield backends.SQLiteBackend(path)
        return
    import d1_server

    server = request.getfixturevalue("d1_stand_in")
    server.path = path
    monkeypatch.setattr(backends, "D1_API", server.url)
    backend = backends.D1Backend(d1_server.ACCOUNT, d1_server.DATABASE, d1_server.TOKEN)
    yield backend
    backend.close()


@pytest.fixture
def db(monkeypatch, db_backend):
    from sqlite_db import Database

    from app import database

    seeded = Database(db_backend)
    monkeypatch.setattr(database, "_backend", seeded)
    seeded.add("users", {"id": USER_ID, "email": "one@example.com"})
    seeded.add("users", {"id": OTHER_USER_ID, "email": "two@example.com"})
    return seeded


@pytest.fixture
def voice(monkeypatch):
    """A stand-in for the voice agent module."""
    state = SimpleNamespace(connected=True)
    module = types.ModuleType("app.voice.agent")
    module.is_agent_connected = lambda: state.connected
    module.validate_voice_config = lambda: None

    async def start_agent():
        pass

    module.start_agent = start_agent
    monkeypatch.setitem(sys.modules, "app.voice.agent", module)
    return state


@pytest.fixture
def dialer(monkeypatch):
    """Records outbound calls in place of the Piopiy REST client."""
    from config import settings

    monkeypatch.setattr(settings, "PIOPIY_API_TOKEN", "test-token")
    monkeypatch.setattr(settings, "AGENT_ID", "agent-test@workspace")
    monkeypatch.setattr(settings, "PIOPIY_CALLER_ID", "919999900000")
    state = SimpleNamespace(calls=[], errors=[])

    def call(**options):
        if state.errors:
            raise state.errors.pop(0)
        state.calls.append(options)
        return {"status": "queued"}

    client = SimpleNamespace(ai=SimpleNamespace(call=call))
    monkeypatch.setattr("piopiy.voice.client.RestClient", lambda token: client)
    return state


@pytest.fixture
def queue(monkeypatch):
    """Captures scheduled tasks instead of starting timers."""
    from app.services import local_scheduler

    tasks = []

    def schedule(path, payload, delay_seconds, key):
        tasks.append(SimpleNamespace(path=path, payload=payload, delay=delay_seconds, key=key))
        return True

    monkeypatch.setattr(local_scheduler, "schedule", schedule)
    return tasks


@pytest.fixture
def backend(db, voice, dialer, monkeypatch):
    """Everything a worker needs, with calling hours always open."""
    monkeypatch.setattr(
        "app.services.call_workers.within_calling_hours", lambda tz, now=None: True
    )
    return SimpleNamespace(db=db, voice=voice, dialer=dialer)


@pytest.fixture
def add_parent(db):
    count = 0

    def add(**values):
        nonlocal count
        count += 1
        row = {
            "user_id": USER_ID,
            "name": "Asha",
            "phone_number": f"+91999990000{count}",
            "daily_call_time": "09:00",
            **values,
        }
        return db.add("parents", row)

    return add


@pytest.fixture
def add_log(db):
    def add(parent, **values):
        return db.add("call_logs", {"parent_id": parent["id"], **values})

    return add


@pytest.fixture
def client(backend):
    """An API client signed in as USER_ID. The lifespan is not run."""
    from fastapi.testclient import TestClient

    from app.dependencies import get_current_user_id
    from main import app

    app.dependency_overrides[get_current_user_id] = lambda: USER_ID
    yield TestClient(app)
    app.dependency_overrides.clear()
