"""The database layer: what SQLite and D1 must guarantee, and how failures look."""

import sqlite3
import stat
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlite_db import db_error

from app import database
from app.db import backends
from app.db.query import COLUMNS, DatabaseError, Query, Statement, timestamp
from app.services.call_workers import is_nonrecoverable
from config import settings
from conftest import OTHER_USER_ID, USER_ID


def parent_row(number, user_id=USER_ID, **values):
    return {
        "user_id": user_id,
        "name": "Asha",
        "phone_number": f"+9199999000{number:02}",
        "daily_call_time": "09:00",
        **values,
    }


def failure(action) -> DatabaseError:
    with pytest.raises(DatabaseError) as error:
        action()
    return error.value


def together(count, action):
    """Run `action` in `count` threads at once; the results, errors included."""
    barrier, results = threading.Barrier(count), []

    def run(number):
        barrier.wait()
        try:
            results.append(action(number))
        except DatabaseError as e:
            results.append(e)

    threads = [threading.Thread(target=run, args=(n,)) for n in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_schema_applies_twice_and_matches_the_column_lists(db):
    db.apply_schema()
    db.apply_schema()
    assert len(db.rows("system_controls")) == 1
    for name, columns in COLUMNS.items():
        statement = Statement(f"SELECT * FROM pragma_table_info('{name}')", (), name, "select")
        assert {row["name"] for row in db.run(statement)} == set(columns), name
    made = db.run(Statement("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' "
                            "ESCAPE '\\'", (), "users", "select"))
    assert {row["name"] for row in made} == set(COLUMNS), "a table of the schema is not listed"


def test_values_come_back_with_their_types(db):
    parent = db.add("parents", parent_row(1, takes_medications=True))
    assert parent["takes_medications"] is True and parent["is_active"] is True
    assert parent["allow_audio_recording"] is None
    assert parent["ad_hoc_calls_remaining"] == 5
    log = db.add("call_logs", {"parent_id": parent["id"], "extracted_data": {"mood": "अच्छा"}})
    assert log["extracted_data"] == {"mood": "अच्छा"} and log["is_ad_hoc"] is False
    assert db.rows("parent_dynamic_memory")[0]["parent_id"] == parent["id"]


def test_times_are_compared_as_moments_not_as_text(db):
    india = timezone(timedelta(hours=5, minutes=30))
    nine = datetime(2030, 3, 11, 9, 0, tzinfo=india)  # 03:30 UTC
    parent = db.add("parents", parent_row(1, next_call_at=nine.isoformat()))
    assert parent["next_call_at"] == "2030-03-11T03:30:00.000000+00:00"
    due = lambda at: Query(db, "parents").gte("next_call_at", at).execute().data  # noqa: E731
    assert due("2030-03-11T09:00:00+05:30") and due("2030-03-11T03:29:59.999999Z")
    assert not due("2030-03-11T08:30:00+00:00")
    assert timestamp("2030-03-11T09:00:00") == "2030-03-11T09:00:00.000000+00:00"
    with pytest.raises(TypeError):
        timestamp("soon")


@pytest.mark.parametrize(
    "values,code",
    [
        ({"phone_number": "+919999900001"}, "23505"),
        ({"phone_number": "+919999900002", "user_id": "nobody"}, "23503"),
        ({"phone_number": "+919999900002", "ad_hoc_calls_remaining": -1}, "23514"),
        ({"phone_number": "+919999900002", "call_count": "many"}, "22P02"),
    ],
)
def test_broken_rules_have_standard_codes(db, values, code):
    db.add("parents", parent_row(1))
    assert failure(lambda: db.add("parents", parent_row(9) | values)).code == code


def test_a_removed_number_can_be_used_again(db):
    db.add("parents", parent_row(1, is_active=False))
    db.add("parents", parent_row(1))


def test_four_parents_at_most_even_when_added_at_once(db):
    results = together(
        12, lambda n: Query(db.real, "parents").insert(parent_row(n + 10)).execute()
    )
    refused = [r for r in results if isinstance(r, DatabaseError)]
    assert len(results) - len(refused) == 4 and len(db.rows("parents")) == 4
    assert {(e.code, "maximum of 4" in e.message) for e in refused} == {("23514", True)}
    db.add("parents", parent_row(30, user_id=OTHER_USER_ID))  # the limit is per user


def test_only_one_caller_wins_a_status_change(db):
    parent = db.add("parents", parent_row(1))
    log = db.add("call_logs", {"parent_id": parent["id"]})
    claim = lambda _: (  # noqa: E731
        Query(db.real, "call_logs")
        .update({"status": "processing"})
        .eq("id", log["id"])
        .in_("status", ["pending", "in-progress"])
        .execute()
        .data
    )
    assert sum(len(rows) for rows in together(16, claim)) == 1


def test_deleting_a_user_removes_their_data(db):
    parent = db.add("parents", parent_row(1))
    db.add("call_logs", {"parent_id": parent["id"]})
    Query(db.real, "users").delete().eq("id", USER_ID).execute()
    for name in ("parents", "call_logs", "parent_dynamic_memory"):
        assert db.rows(name) == [], name


@pytest.mark.parametrize(
    "build",
    [
        lambda: database.table("sqlite_master"),
        lambda: database.table("users").select("email; DROP TABLE users"),
        lambda: database.table("users").eq("1=1 --", "x"),
        lambda: database.table("users").order("nope"),
        lambda: database.table("users").update({"nope": 1}).eq("id", "x").statement(),
        lambda: database.table("users").eq("id", None),
        lambda: database.table("users").delete().statement(),
        lambda: database.table("users").update({"name": "x"}).statement(),
    ],
)
def test_only_known_names_and_bounded_writes(db, build):
    with pytest.raises(TypeError):
        build()


def test_values_are_bound_not_pasted(db):
    hostile = "x'); DROP TABLE users; --"
    Query(db.real, "users").update({"name": hostile}).eq("id", USER_ID).execute()
    assert db.row("users", USER_ID)["name"] == hostile
    assert len(db.rows("users")) == 2
    assert database.table("users").eq("name", hostile).statement().params == (hostile,)


@pytest.mark.asyncio
async def test_the_latest_call_of_each_parent_is_listed(db):
    first, second = db.add("parents", parent_row(1)), db.add("parents", parent_row(2))
    db.add("call_logs", {"parent_id": first["id"], "created_at": "2030-01-02T00:00:00Z"})
    newest = db.add("call_logs", {"parent_id": first["id"], "created_at": "2030-01-03T00:00:00Z"})
    family = await database.get_family(USER_ID)
    assert [[c["id"] for c in p["call_logs"]] for p in family] == [[newest["id"]], []]
    assert family[1]["id"] == second["id"]
    assert await database.get_family(OTHER_USER_ID) == []


@pytest.mark.asyncio
async def test_a_parent_carries_only_the_owners_name(db):
    db.row("users", USER_ID)["name"] = "Ravi"
    parent = db.add("parents", parent_row(1))
    assert (await database.get_parent_context(parent["id"]))["users"] == {"name": "Ravi"}


@pytest.mark.asyncio
async def test_a_missing_column_is_reported_at_startup(db, capsys):
    db.fail("call_logs", "select", db_error(None, "no such column: next_retry_at"))
    seen = []
    sink = database.logger.add(seen.append)
    try:
        await database.check_connection()
    finally:
        database.logger.remove(sink)
    assert any("app.migrate" in line for line in seen)


FIXTURES = Path(__file__).parent / "fixtures"
OLDER_SCHEMAS = ("schema_m2_3.sql", "schema_m2_4.sql", "schema_m2_5.sql")


def make_older_database(path, schema=OLDER_SCHEMAS[0]):
    """The database as an earlier release left it, holding one family and one call."""
    path.unlink()
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript((FIXTURES / schema).read_text(encoding="utf-8"))
        connection.execute("INSERT INTO users (id, email) VALUES ('old-user', 'old@example.com')")
        connection.execute(
            "INSERT INTO parents (id, user_id, name, phone_number, daily_call_time) "
            "VALUES ('old-parent', 'old-user', 'Asha', '+919999900055', '09:00')"
        )
        connection.execute(
            "INSERT INTO call_logs (id, parent_id, status, summary) "
            "VALUES ('old-call', 'old-parent', 'completed', 'Slept well.')"
        )
        connection.commit()


def table_shapes(path):
    with closing(sqlite3.connect(path)) as connection:
        return {name: connection.execute(f"PRAGMA table_info({name})").fetchall() for name in COLUMNS}


@pytest.mark.parametrize("schema", OLDER_SCHEMAS)
def test_an_older_database_gains_what_is_new_and_keeps_its_rows(
    db_backend, tmp_path, empty_database, schema
):
    path = tmp_path / "test.db"
    make_older_database(path, schema)
    db_backend.apply_schema()
    db_backend.apply_schema()  # a second start changes nothing

    parent = Query(db_backend, "parents").execute().data[0]
    assert parent["name"] == "Asha" and parent["language"] is None
    assert parent["weekly_call_goal"] == 3
    assert Query(db_backend, "family_calls").execute().data == []
    assert Query(db_backend, "users").execute().data[0]["reading_language"] is None
    assert Query(db_backend, "call_logs").execute().data[0]["summary"] == "Slept well."
    assert table_shapes(path) == table_shapes(empty_database)


@pytest.mark.asyncio
@pytest.mark.parametrize("schema", OLDER_SCHEMAS)
async def test_an_older_database_is_reported_at_startup(db_backend, tmp_path, monkeypatch, schema):
    make_older_database(tmp_path / "test.db", schema)
    monkeypatch.setattr(database, "_backend", db_backend)
    seen = []
    sink = database.logger.add(seen.append)
    try:
        await database.check_connection()
    finally:
        database.logger.remove(sink)
    assert any("app.migrate" in line for line in seen)


def test_the_local_file_is_private(tmp_path):
    backend = backends.SQLiteBackend(tmp_path / "data" / "new.db")
    backend.apply_schema()
    assert stat.S_IMODE((tmp_path / "data" / "new.db").stat().st_mode) == 0o600


def test_a_missing_file_is_not_recreated(tmp_path):
    backend = backends.SQLiteBackend(tmp_path / "gone.db")
    assert failure(lambda: Query(backend, "users").execute()).code is None
    assert not (tmp_path / "gone.db").exists()


def test_d1_needs_all_three_settings(monkeypatch):
    monkeypatch.setattr(settings, "DB_BACKEND", "d1")
    monkeypatch.setattr(settings, "CLOUDFLARE_ACCOUNT_ID", "account-value")
    with pytest.raises(RuntimeError) as error:
        backends.create_backend(settings)
    message = str(error.value)
    assert "CLOUDFLARE_D1_DATABASE_ID" in message and "CLOUDFLARE_API_TOKEN" in message
    assert "account-value" not in message


# --- D1 over HTTP ------------------------------------------------------------


@pytest.fixture
def d1(tmp_path, d1_stand_in, monkeypatch):
    import d1_server

    d1_stand_in.path = tmp_path / "d1.db"
    backends.SQLiteBackend(d1_stand_in.path).apply_schema()
    monkeypatch.setattr(backends, "D1_API", d1_stand_in.url)
    backend = backends.D1Backend(d1_server.ACCOUNT, d1_server.DATABASE, d1_server.TOKEN)
    del d1_stand_in.requests[:]
    yield backend
    backend.close()


def test_d1_sends_strings_and_reads_rows_back(d1, d1_stand_in):
    d1.apply_schema()  # one statement to a request, triggers included, and safe to repeat
    Query(d1, "users").insert({"id": "u", "email": "u@example.com", "age": 41}).execute()
    assert d1_stand_in.requests[-1]["params"] == ["u", "u@example.com", "41"]
    assert Query(d1, "users").eq("id", "u").maybe_single().execute().data["age"] == 41
    error = failure(
        lambda: Query(d1, "users").insert({"id": "v", "email": "u@example.com"}).execute()
    )
    assert error.code == "23505" and not is_nonrecoverable(error)


def test_d1_batch_is_all_or_nothing(d1):
    insert = lambda i: Query(d1, "users").insert({"id": i, "email": "a@example.com"}).statement()  # noqa: E731
    assert failure(lambda: d1.batch([insert("1"), insert("2")])).code == "23505"
    assert Query(d1, "users").execute().data == []


@pytest.mark.parametrize(
    "answer",
    [
        lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("slow")),
        lambda request: httpx.Response(502, text="<html>Bad gateway</html>"),
        lambda request: httpx.Response(200, json=["unexpected"]),
        lambda request: httpx.Response(
            401, json={"success": False, "errors": [{"message": "Authentication error"}]}
        ),
        lambda request: httpx.Response(429, json={"success": False, "errors": []}),
    ],
)
def test_a_d1_outage_is_not_mistaken_for_a_missing_record(d1, answer):
    d1._client = httpx.Client(transport=httpx.MockTransport(answer))
    error = failure(lambda: Query(d1, "users").execute())
    # Neither a ValueError nor a 4xx status: the call code would drop the task for either.
    assert error.code is None and not is_nonrecoverable(error)
    assert not isinstance(error, ValueError) and not hasattr(error, "status_code")
