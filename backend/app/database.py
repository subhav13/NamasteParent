"""The database, and the queries shared across the app: a SQLite file or Cloudflare D1.

Only the API reaches it, so every caller must check ownership.
"""

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from app import languages
from app.db.backends import SQLiteBackend, create_backend
from app.db.query import DatabaseError, Query, Statement, decode, encode
from app.logger import logger
from app.utils.scheduling import metrics_date, to_local, utc_now
from config import settings

__all__ = ["DatabaseError", "Query", "execute", "table", "with_retries"]

# For the reads and writes a call cannot do without: enough to ride out a brief error.
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.5
# For a call's result, which nobody is waiting on and which must not be lost. The sweep for stuck
# calls steps in 30 minutes after a call was placed, so this and the longest call must fit inside.
OUTAGE_PATIENCE_SECONDS = 10 * 60
MAX_OUTAGE_DELAY_SECONDS = 30
_sleep, _clock = asyncio.sleep, time.monotonic  # replaced by tests

T = TypeVar("T")

_backend = None


def backend():
    """Created on first use, so that importing the app touches nothing."""
    global _backend
    if _backend is None:
        _backend = create_backend(settings)
    return _backend


def table(name: str) -> Query:
    return Query(backend(), name)


def prepare() -> None:
    """Set up a local database file. A shared D1 database only changes on `app.migrate`."""
    if isinstance(backend(), SQLiteBackend):
        backend().apply_schema()


async def _sql(name: str, op: str, sql: str, *params: str) -> list[dict[str, Any]]:
    """For the few statements the builder cannot express."""
    rows = await asyncio.to_thread(backend().run, Statement(sql, params, name, op))
    return [decode(row) for row in rows]


async def execute(query):
    """Run a blocking query off the event loop."""
    return await asyncio.to_thread(query.execute)


async def execute_all(statements: list[Statement]) -> None:
    """Several writes that must all happen, or none of them."""
    await asyncio.to_thread(backend().batch, statements)


async def with_retries(operation: Callable[[], Awaitable[T]], *, patience: float = 0) -> T:
    """Run a critical read or idempotent write, trying a few times.

    With `patience`, a database that cannot be reached is then waited for, for that many seconds,
    at growing intervals. `operation` must build a fresh query each time it is called.
    """
    deadline = _clock() + patience
    attempt = 0
    while True:
        attempt += 1
        try:
            return await operation()
        except ValueError:  # there is no such record: trying again cannot help
            raise
        except Exception as e:
            delay = RETRY_DELAY_SECONDS * attempt
            if attempt >= ATTEMPTS:
                # A broken rule carries a code, and would be broken again.
                unreachable = isinstance(e, DatabaseError) and e.code is None
                delay = min(2 ** (attempt - ATTEMPTS + 1), MAX_OUTAGE_DELAY_SECONDS)
                if not unreachable or _clock() + delay > deadline:
                    raise
            logger.warning(f"[Database] {type(e).__name__}; trying again.")
            await _sleep(delay)


def _first(response) -> dict[str, Any] | None:
    rows = response.data if response else None
    return rows[0] if rows else None


async def check_connection() -> None:
    try:
        # The newest columns: an older database must be noticed before a call depends on it.
        await execute(table("call_logs").select("failure_reason, next_retry_at").limit(1))
        await execute(table("user_credentials").select("token_version").limit(1))
        await execute(table("users").select("reading_language").limit(1))
        await execute(table("parents").select("language, weekly_call_goal").limit(1))
        await execute(table("family_calls").select("day").limit(1))
        await execute(table("translation_usage").select("day").limit(1))
        await execute(table("call_translations").select("language").limit(1))
        await execute(table("care_reminders").select("slots").limit(1))
        await execute(table("document_usage").select("day").limit(1))
        await execute(table("family_questions").select("unreached").limit(1))
        await execute(table("prescriptions").select("second_reading").limit(1))
        await execute(table("rehearsal_usage").select("day").limit(1))
        logger.info(f"[Database] {settings.DB_BACKEND} database is ready.")
    except Exception as e:
        logger.error(
            f"[Database] The database is not ready ({type(e).__name__}). "
            "Run `python -m app.migrate` from backend/ and check the database settings."
        )


async def get_session(user_id: str) -> dict[str, Any] | None:
    """What a token is checked against."""
    rows = await _sql(
        "users",
        "select",
        "SELECT users.deleted_at, user_credentials.token_version FROM users "
        "JOIN user_credentials ON user_credentials.user_id = users.id WHERE users.id = ?",
        user_id,
    )
    return rows[0] if rows else None


async def get_login(email: str) -> dict[str, Any] | None:
    """What a password is checked against."""
    rows = await _sql(
        "users",
        "select",
        "SELECT users.id, users.email, users.name, users.deleted_at, "
        "user_credentials.password_hash, user_credentials.token_version FROM users "
        "JOIN user_credentials ON user_credentials.user_id = users.id WHERE users.email = ?",
        email,
    )
    return rows[0] if rows else None


async def get_parent_context(parent_id: str) -> dict[str, Any]:
    """The parent row, with the owner's name (and nothing else of theirs) under `users`."""
    rows = await _sql(
        "parents",
        "select",
        "SELECT parents.*, users.name AS owner_name FROM parents "
        "LEFT JOIN users ON users.id = parents.user_id WHERE parents.id = ?",
        parent_id,
    )
    if not rows:
        raise ValueError("Parent not found.")
    parent = rows[0]
    parent["users"] = {"name": parent.pop("owner_name")}
    await _mark_confirmed_medicines([parent])
    return parent


async def _mark_confirmed_medicines(parents: list[dict[str, Any]]) -> None:
    """`medicines_confirmed`: whether a medicine the family confirmed is running today.

    Worked out on every read and never stored, so it cannot drift from the documents.
    """
    days = [
        [p["id"], to_local(utc_now(), p.get("timezone")).date().isoformat()] for p in parents
    ]
    rows = await _sql(
        "care_reminders",
        "select",
        "SELECT json_extract(wanted.value, '$[0]') AS parent_id FROM json_each(?) AS wanted "
        "WHERE EXISTS (SELECT 1 FROM care_reminders AS r "
        "JOIN prescriptions AS p ON p.id = r.prescription_id "
        "WHERE r.parent_id = json_extract(wanted.value, '$[0]') AND r.kind = 'medicine' "
        "AND p.status = 'confirmed' AND r.starts_on <= json_extract(wanted.value, '$[1]') "
        "AND (r.ends_on IS NULL OR r.ends_on >= json_extract(wanted.value, '$[1]')))",
        encode("extracted_data", days),
    )
    running = {row["parent_id"] for row in rows}
    for parent in parents:
        parent["medicines_confirmed"] = parent["id"] in running


async def get_family(user_id: str) -> list[dict[str, Any]]:
    """A user's active parents, each with its memory and its latest call."""
    response = await execute(
        table("parents")
        .select("*")
        .eq("user_id", user_id)
        .eq("is_active", True)
        .is_("deleted_at", "null")
        .order("created_at")
    )
    parents = response.data
    if not parents:
        return []
    ids = [parent["id"] for parent in parents]
    memories = await execute(
        table("parent_dynamic_memory")
        .select("parent_id, rolling_short_term_context")
        .in_("parent_id", ids)
    )
    latest = await _sql(
        "call_logs",
        "select",
        "SELECT * FROM call_logs WHERE id IN ("
        "SELECT (SELECT id FROM call_logs AS newest WHERE newest.parent_id = wanted.value "
        "ORDER BY newest.created_at DESC, newest.rowid DESC LIMIT 1) "
        "FROM json_each(?) AS wanted)",
        encode("extracted_data", ids),
    )
    memory = {row.pop("parent_id"): row for row in memories.data}
    calls = {row["parent_id"]: row for row in latest}
    for parent in parents:
        parent["parent_dynamic_memory"] = memory.get(parent["id"])
        parent["call_logs"] = [calls[parent["id"]]] if parent["id"] in calls else []
    await _mark_confirmed_medicines(parents)
    return parents


async def increment_parent_call_count(parent_id: str, context: str) -> None:
    """Count the call and store the new note. Not idempotent, so never retried."""
    await _sql(
        "parent_dynamic_memory",
        "rpc",
        "UPDATE parent_dynamic_memory SET call_count = call_count + 1, "
        "rolling_short_term_context = ?, last_call_at = ? WHERE parent_id = ?",
        context,
        encode("last_call_at", utc_now()),
        parent_id,
    )


async def get_reading_language(user_id: str) -> str:
    rows = (await execute(table("users").select("reading_language").eq("id", user_id))).data
    return languages.reading_language(rows[0]["reading_language"] if rows else None)


async def get_translations(user_id: str, call_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The saved notes, of these calls, that are in this user's reading language."""
    if not call_ids:
        return {}
    rows = await _sql(
        "call_translations",
        "select",
        "SELECT t.call_log_id, t.language, t.summary, t.concerns FROM call_translations AS t "
        "JOIN users AS u ON u.reading_language = t.language "
        "WHERE u.id = ? AND t.call_log_id IN (SELECT value FROM json_each(?))",
        user_id,
        encode("extracted_data", call_ids),
    )
    return {row.pop("call_log_id"): row for row in rows}


async def take_translation_allowance(user_id: str, characters: int, limit: int) -> bool:
    return await _take_allowance("translation_usage", "characters", user_id, characters, limit)


async def take_document_allowance(user_id: str, pages: int, limit: int) -> bool:
    return await _take_allowance("document_usage", "pages", user_id, pages, limit)


async def return_document_allowance(user_id: str, pages: int) -> None:
    """For pages that were counted and then never read."""
    await _sql(
        "document_usage",
        "rpc",
        "UPDATE document_usage SET pages = max(0, pages - CAST(? AS INTEGER)) "
        "WHERE user_id = ? AND day = ?",
        str(pages),
        user_id,
        utc_now().date().isoformat(),
    )


async def take_rehearsal(who: str, limit: int) -> bool:
    """Count one talk against today (UTC). False, and nothing counted, if the day's are used up.
    One statement, so talks asked for at once cannot both slip under the limit."""
    most = str(limit)
    rows = await _sql(
        "rehearsal_usage",
        "rpc",
        "INSERT INTO rehearsal_usage (who, day, sessions) "
        "SELECT ?, ?, 1 WHERE 1 <= CAST(? AS INTEGER) "
        "ON CONFLICT (who, day) DO UPDATE SET sessions = sessions + 1 "
        "WHERE sessions < CAST(? AS INTEGER) RETURNING sessions",
        who,
        utc_now().date().isoformat(),
        most,
        most,
    )
    return bool(rows)


async def rehearsals_today(who: str) -> int:
    """How many talks have been counted against today (UTC). Counts nothing."""
    response = await execute(table("rehearsal_usage").select("sessions").eq("who", who)
                             .eq("day", utc_now().date().isoformat()).maybe_single())
    return int(response.data["sessions"]) if response and response.data else 0


async def return_rehearsal(who: str) -> None:
    """For a talk that was counted and then could not start."""
    await _sql(
        "rehearsal_usage",
        "rpc",
        "UPDATE rehearsal_usage SET sessions = max(0, sessions - 1) WHERE who = ? AND day = ?",
        who,
        utc_now().date().isoformat(),
    )


async def _take_allowance(name: str, unit: str, user_id: str, amount: int, limit: int) -> bool:
    """Count an amount against the account's day (UTC). False, and nothing counted, if that
    would pass the limit. One statement, so requests made at once cannot both slip under it."""
    count, most = str(amount), str(limit)
    rows = await _sql(
        name,
        "rpc",
        f"INSERT INTO {name} (user_id, day, {unit}) "
        "SELECT ?, ?, CAST(? AS INTEGER) WHERE CAST(? AS INTEGER) <= CAST(? AS INTEGER) "
        f"ON CONFLICT (user_id, day) DO UPDATE SET {unit} = {unit} + excluded.{unit} "
        f"WHERE {unit} + excluded.{unit} <= CAST(? AS INTEGER) RETURNING {unit}",
        user_id,
        utc_now().date().isoformat(),
        count,
        count,
        most,
        most,
    )
    return bool(rows)


async def get_confirmed_reminders(parent_id: str) -> list[dict[str, Any]]:
    """What a call may bring up: only from documents a family member has confirmed."""
    return await _sql(
        "care_reminders",
        "select",
        "SELECT r.kind, r.title, r.slots, r.starts_on, r.ends_on FROM care_reminders AS r "
        "JOIN prescriptions AS p ON p.id = r.prescription_id "
        "WHERE r.parent_id = ? AND p.status = 'confirmed' ORDER BY p.created_at DESC, r.id",
        parent_id,
    )


async def add_family_call(parent_id: str, day: str) -> None:
    """One row a day. Saying it again only moves the moment on: they have talked again since."""
    await _sql(
        "family_calls",
        "rpc",
        "INSERT INTO family_calls (parent_id, day, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT (parent_id, day) DO UPDATE SET created_at = excluded.created_at",
        parent_id,
        day,
        encode("created_at", utc_now()),
    )


async def remove_family_call(parent_id: str, day: str) -> None:
    await execute(table("family_calls").delete().eq("parent_id", parent_id).eq("day", day))


async def family_call_days(parent_id: str, since: str) -> list[dict[str, str]]:
    response = await execute(
        table("family_calls")
        .select("day, created_at")
        .eq("parent_id", parent_id)
        .gte("day", since)
        .order("day")
    )
    return response.data


async def add_family_question(
    parent_id: str, text: str, language: str, limit: int
) -> dict[str, Any] | None:
    """Saved unless `limit` are already waiting, in one statement: two at once cannot pass it."""
    rows = await _sql(
        "family_questions",
        "rpc",
        "INSERT INTO family_questions (id, parent_id, text, language, created_at) "
        "SELECT ?, ?, ?, ?, ? WHERE (SELECT count(*) FROM family_questions "
        f"WHERE parent_id = ? AND status = 'waiting') < {int(limit)} RETURNING *",
        str(uuid.uuid4()),
        parent_id,
        text,
        language,
        encode("created_at", utc_now()),
        parent_id,
    )
    return rows[0] if rows else None


async def family_questions(parent_id: str, limit: int = 20) -> list[dict[str, Any]]:
    """The newest first."""
    response = await execute(
        table("family_questions")
        .select("*")
        .eq("parent_id", parent_id)
        .order("created_at", desc=True)
        .limit(limit)
    )
    return response.data


async def questions_of_call(call_id: str) -> list[dict[str, Any]]:
    response = await execute(
        table("family_questions").select("*").eq("call_id", call_id).order("created_at")
    )
    return response.data


async def update_family_question(question_id: str, changes: dict[str, Any]) -> None:
    await execute(table("family_questions").update(changes).eq("id", question_id))


async def remove_family_question(parent_id: str, question_id: str) -> None:
    await execute(
        table("family_questions").delete().eq("parent_id", parent_id).eq("id", question_id)
    )


async def soft_delete_parents(column: str, value: str, deleted_by: str) -> None:
    await execute(
        table("parents")
        .update({"is_active": False, "deleted_at": utc_now().isoformat(), "deleted_by": deleted_by})
        .eq(column, value)
    )


async def get_parent_memory(parent_id: str) -> dict[str, Any]:
    response = await execute(
        table("parent_dynamic_memory").select("*").eq("parent_id", parent_id).maybe_single()
    )
    if not response or not response.data:
        raise ValueError("No memory row for this parent.")
    return response.data


async def get_today_metrics(parent_id: str, timezone_str: str = "Asia/Kolkata") -> dict | None:
    try:
        response = await execute(
            table("parent_daily_metrics")
            .select("*")
            .eq("parent_id", parent_id)
            .eq("date", metrics_date(timezone_str))
        )
    except Exception as e:
        logger.error(f"[Database] Could not read today's metrics ({type(e).__name__}).")
        return None
    return _first(response)


async def insert_pending_call_log(
    call_id: str, parent_id: str, attempt_count: int = 1, is_ad_hoc: bool = False
) -> None:
    """Raises on failure so callers can tell a missing parent from a transient error."""
    await execute(
        table("call_logs").insert(
            {
                "id": call_id,
                "parent_id": parent_id,
                "status": "pending",
                "attempt_count": attempt_count,
                "is_ad_hoc": is_ad_hoc,
            }
        )
    )


async def update_call_log(call_id: str, updates: dict[str, Any]) -> None:
    response = await execute(table("call_logs").update(updates).eq("id", call_id))
    if not response.data:
        logger.warning(f"[Database] No call log {call_id} to update.")


async def get_call_log(call_id: str) -> dict[str, Any] | None:
    return _first(await execute(table("call_logs").select("*").eq("id", call_id)))


async def get_parent_call_logs(parent_id: str, limit: int = 30) -> list[dict[str, Any]]:
    response = await execute(
        table("call_logs")
        .select("*")
        .eq("parent_id", parent_id)
        .order("created_at", desc=True)
        .limit(limit)
    )
    return response.data or []


async def get_calls_since(parent_id: str, since_iso: str) -> list[dict[str, Any]]:
    response = await execute(
        table("call_logs").select("*").eq("parent_id", parent_id).gte("created_at", since_iso)
    )
    return response.data or []
