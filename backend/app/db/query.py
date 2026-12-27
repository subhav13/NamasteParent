"""A small query builder for SQLite, used for a local file and for Cloudflare D1.

Every value is bound as a string, because D1's REST API takes only strings, and typed columns
convert it. Table and column names are checked against the lists below, so nothing from a
request can become SQL text.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

COLUMNS = {
    "users": (
        "id", "email", "name", "phone_number", "age", "gender", "deleted_at", "deleted_by",
        "reading_language",
    ),
    "user_credentials": ("user_id", "password_hash", "token_version"),
    "parents": (
        "id", "user_id", "name", "phone_number", "child_name", "age", "gender",
        "medical_context", "takes_medications", "daily_call_time", "call_frequency", "timezone",
        "verification_status", "consent_confirmed_at", "allow_audio_recording", "call_count",
        "ad_hoc_calls_remaining", "ad_hoc_reset_month", "reschedule_count_this_week",
        "reschedule_window_start", "next_call_at", "paused_until", "is_active", "deleted_at",
        "deleted_by", "created_at", "language", "weekly_call_goal",
    ),
    "call_logs": (
        "id", "parent_id", "status", "attempt_count", "is_ad_hoc", "transcript", "summary",
        "extracted_data", "recording_url", "failure_reason", "next_retry_at", "created_at",
    ),
    "parent_dynamic_memory": (
        "parent_id", "call_count", "rolling_short_term_context", "last_call_at",
    ),
    "parent_daily_metrics": (
        "id", "parent_id", "date", "mood_score", "nutrition_score", "medication_score",
        "sleep_score", "concerns_count", "vitality_score", "raw_report", "coverage_report",
        "coverage_score", "report_state",
    ),
    "family_calls": ("parent_id", "day", "created_at"),
    "system_controls": ("id", "communications_stopped", "reason", "updated_at", "updated_by"),
    "translation_usage": ("user_id", "day", "characters"),
    "document_usage": ("user_id", "day", "pages"),
    "rehearsal_usage": ("who", "day", "sessions"),
    "prescriptions": (
        "id", "parent_id", "kind", "status", "job_id", "draft", "created_at", "second_reading",
    ),
    "care_reminders": (
        "id", "parent_id", "prescription_id", "kind", "title", "strength", "slots", "starts_on",
        "ends_on",
    ),
    "call_translations": ("call_log_id", "language", "summary", "concerns", "created_at"),
    "family_questions": (
        "id", "parent_id", "text", "language", "status", "unanswered", "call_id",
        "counted_call_id", "answer", "answer_to", "created_at", "unchecked", "unreached",
    ),
}
TIMESTAMPS = frozenset({
    "deleted_at", "consent_confirmed_at", "reschedule_window_start", "next_call_at",
    "paused_until", "next_retry_at", "created_at", "last_call_at", "updated_at",
})
# SQLite has no booleans or JSON type: these are turned back into both when read.
FLAGS = frozenset({
    "is_active", "takes_medications", "allow_audio_recording", "is_ad_hoc",
    "communications_stopped",
})
JSON_COLUMNS = frozenset({
    "extracted_data", "raw_report", "coverage_report", "concerns", "draft", "slots",
    "second_reading",
})

# SQLite's messages, which D1 passes on, as the standard codes the callers check for.
_CODES = (
    ("UNIQUE constraint failed", "23505"),
    ("FOREIGN KEY constraint failed", "23503"),
    ("CHECK constraint failed", "23514"),
    ("maximum of 4 parents", "23514"),
    ("NOT NULL constraint failed", "23502"),
    ("cannot store", "22P02"),
)


class DatabaseError(Exception):
    """A query that failed. `code` is None when the database itself could not be used.

    There is deliberately no `status_code`: the call code drops a task on a 4xx, and a wrong
    Cloudflare token must not do that.
    """

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.message, self.code = message, code


def error_from_message(message: str) -> DatabaseError:
    return DatabaseError(message, next((code for text, code in _CODES if text in message), None))


def timestamp(value: str | datetime) -> str:
    """Fixed-width UTC. Call times arrive with offsets, and would sort wrongly as text."""
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (AttributeError, ValueError) as e:  # not ValueError: that means "no such record"
        raise TypeError("Not a timestamp.") from e


def encode(column: str, value: Any) -> str | None:
    if value is None:
        return None
    if column in TIMESTAMPS:
        return timestamp(value)
    if isinstance(value, bool):
        return "1" if value else "0"
    if column in JSON_COLUMNS:
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (str, int, float)):
        return str(value)
    raise TypeError(f"Cannot store a {type(value).__name__} in {column}.")


def decode(row: dict[str, Any]) -> dict[str, Any]:
    for column, value in row.items():
        if value is None:
            continue
        if column in FLAGS:
            row[column] = bool(value)
        elif column in JSON_COLUMNS and isinstance(value, str):
            row[column] = json.loads(value)
    return row


@dataclass(frozen=True)
class Statement:
    sql: str
    params: tuple[str, ...]
    table: str  # with `op`, what the statement is for
    op: str


class Query:
    """One statement on one table, built by chaining and run by `execute`."""

    def __init__(self, backend, table: str):
        if table not in COLUMNS:
            raise TypeError(f"Unknown table {table!r}.")
        self._backend, self._table = backend, table
        self._op, self._columns = "select", "*"
        self._values: dict[str, Any] = {}
        self._conflict: tuple[str, ...] = ()
        self._where: list[tuple[str, tuple[str, ...]]] = []
        self._orders: list[tuple[str, str]] = []
        self._limit: int | None = None
        self._single = False
        self._stamp: tuple[str, str, str] | None = None

    def _column(self, name: str) -> str:
        if name not in COLUMNS[self._table]:
            raise TypeError(f"Unknown column {name!r} of {self._table}.")
        return name

    # --- what to do ---

    def select(self, columns: str = "*") -> "Query":
        if columns != "*":
            columns = ", ".join(self._column(c.strip()) for c in columns.split(","))
        self._columns = columns
        return self

    def insert(self, values: dict[str, Any]) -> "Query":
        self._op, self._values = "insert", values
        return self

    def upsert(self, values: dict[str, Any], on_conflict: str) -> "Query":
        self._op, self._values = "upsert", values
        self._conflict = tuple(self._column(c.strip()) for c in on_conflict.split(","))
        return self

    def update(self, values: dict[str, Any]) -> "Query":
        self._op, self._values = "update", values
        return self

    def delete(self) -> "Query":
        self._op = "delete"
        return self

    def stamp(self, column: str, key: str, value: str) -> "Query":
        """In an update, also set one key of a JSON column and keep the rest of it."""
        if column not in JSON_COLUMNS or not key.isidentifier():
            raise TypeError("stamp sets a named key of a JSON column.")
        self._stamp = (self._column(column), key, value)
        return self

    # --- which rows ---

    def _compare(self, column: str, operator: str, value: Any) -> "Query":
        if value is None:
            raise TypeError("Use is_(column, 'null') to match NULL.")
        column = self._column(column)
        self._where.append((f"{column} {operator} ?", (encode(column, value),)))
        return self

    def eq(self, column: str, value: Any) -> "Query":
        return self._compare(column, "=", value)

    def neq(self, column: str, value: Any) -> "Query":
        return self._compare(column, "!=", value)

    def gt(self, column: str, value: Any) -> "Query":
        return self._compare(column, ">", value)

    def gte(self, column: str, value: Any) -> "Query":
        return self._compare(column, ">=", value)

    def in_(self, column: str, values: list[str]) -> "Query":
        # One bound JSON array: D1 allows only 100 parameters, and a busy minute could pass it.
        column = self._column(column)
        if not all(isinstance(value, str) for value in values):
            raise TypeError("in_ takes strings.")
        self._where.append(
            (f"{column} IN (SELECT value FROM json_each(?))", (json.dumps(list(values)),))
        )
        return self

    def is_(self, column: str, value: str) -> "Query":
        if value != "null":
            raise TypeError("is_ only matches 'null'.")
        self._where.append((f"{self._column(column)} IS NULL", ()))
        return self

    def order(self, column: str, desc: bool = False) -> "Query":
        self._orders.append((self._column(column), "DESC" if desc else "ASC"))
        return self

    def limit(self, count: int) -> "Query":
        self._limit = int(count)
        return self

    def maybe_single(self) -> "Query":
        self._single = True
        return self

    # --- running it ---

    def statement(self) -> Statement:
        params: list[str] = []

        def bind(column: str, value: Any) -> str:
            encoded = encode(column, value)
            if encoded is None:
                return "NULL"
            params.append(encoded)
            return "?"

        table = self._table
        if self._stamp and self._op != "update":
            raise TypeError("stamp is part of an update.")
        if self._op in ("insert", "upsert"):
            values = dict(self._values)
            if "id" in COLUMNS[table]:
                values.setdefault("id", str(uuid.uuid4()))
            if "created_at" in COLUMNS[table]:
                values.setdefault("created_at", datetime.now(timezone.utc))
            names = [self._column(name) for name in values]
            marks = ", ".join(bind(name, values[name]) for name in names)
            sql = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({marks})"
            if self._op == "upsert":
                kept = {*self._conflict, "id", "created_at"}
                changes = ", ".join(f"{n} = excluded.{n}" for n in names if n not in kept)
                sql += f" ON CONFLICT ({', '.join(self._conflict)}) DO UPDATE SET {changes}"
            return Statement(sql + " RETURNING *", tuple(params), table, self._op)

        if self._op in ("update", "delete") and not self._where:
            raise TypeError(f"Refusing to {self._op} every row of {table}.")
        if self._op == "update":
            stamped = self._stamp[0] if self._stamp else None
            changes = [
                f"{self._column(name)} = {bind(name, value)}"
                for name, value in self._values.items()
                if name != stamped
            ]
            if self._stamp:
                column, key, mark = self._stamp
                base = bind(column, self._values[column]) if column in self._values else column
                changes.append(f"{column} = json_set(COALESCE({base}, '{{}}'), '$.{key}', ?)")
                params.append(mark)
            sql = f"UPDATE {table} SET {', '.join(changes)}"
        elif self._op == "delete":
            sql = f"DELETE FROM {table}"
        else:
            sql = f"SELECT {self._columns} FROM {table}"

        if self._where:
            sql += " WHERE " + " AND ".join(condition for condition, _ in self._where)
            params += [value for _, values in self._where for value in values]
        if self._op in ("update", "delete"):
            sql += " RETURNING *"
        else:
            if self._orders:
                # Insertion order settles ties.
                order = [*self._orders, ("rowid", self._orders[-1][1])]
                sql += " ORDER BY " + ", ".join(f"{c} {d}" for c, d in order)
            if self._limit is not None:
                sql += f" LIMIT {self._limit}"
        return Statement(sql, tuple(params), table, self._op)

    def execute(self) -> SimpleNamespace | None:
        """`.data` holds the rows read or written. With `maybe_single`, one row or None."""
        rows = [decode(row) for row in self._backend.run(self.statement())]
        if self._single:
            return SimpleNamespace(data=rows[0]) if rows else None
        return SimpleNamespace(data=rows)
