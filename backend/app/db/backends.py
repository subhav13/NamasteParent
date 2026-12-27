"""Where statements run: a local SQLite file, or Cloudflare D1 over its REST API."""

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx

from app.db.query import DatabaseError, Statement, error_from_message

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA = Path(__file__).resolve().parents[2] / "migrations" / "001_schema.sql"
BUSY_SECONDS = 5
D1_API = "https://api.cloudflare.com/client/v4"
D1_TIMEOUT_SECONDS = 15
D1_SETTINGS = ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN")
# `CREATE TABLE IF NOT EXISTS` skips a table that exists, so a database made by an earlier version
# gains these one at a time. Each is also in the schema file, as the last columns of its table.
ADDED_COLUMNS = (
    ("users", "reading_language", "TEXT"),
    ("parents", "language", "TEXT"),
    (
        "parents",
        "weekly_call_goal",
        "INTEGER NOT NULL DEFAULT 3 CHECK (weekly_call_goal BETWEEN 1 AND 7)",
    ),
    ("family_questions", "unchecked", "INTEGER NOT NULL DEFAULT 0"),
    ("family_questions", "unreached", "INTEGER NOT NULL DEFAULT 0"),
    ("prescriptions", "second_reading", "TEXT CHECK (json_valid(second_reading))"),
)


def schema_statements() -> list[str]:
    """The schema, one statement at a time. Trigger bodies keep their semicolons."""
    statements, pending = [], ""
    for line in SCHEMA.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.lstrip().startswith("--"):
            continue
        pending += line
        if sqlite3.complete_statement(pending):
            statements.append(pending.strip())
            pending = ""
    if pending.strip():
        raise RuntimeError("The schema file ends inside a statement.")
    return statements


def column_upgrades(columns_of: Callable[[str], set[str]]) -> list[str]:
    """The statements that add what an older database lacks."""
    return [
        f"ALTER TABLE {table} ADD COLUMN {column} {kind}"
        for table, column, kind in ADDED_COLUMNS
        if column not in columns_of(table)
    ]


class SQLiteBackend:
    """A new connection for each operation: the app queries from several threads."""

    def __init__(self, path: Path):
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        # mode=rw: a database that has gone missing is an error, not a new empty one.
        connection = sqlite3.connect(
            f"{self.path.resolve().as_uri()}?mode=rw",
            uri=True,
            timeout=BUSY_SECONDS,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def run(self, statement: Statement) -> list[dict[str, Any]]:
        return self.batch([statement])[0]

    def batch(self, statements: list[Statement]) -> list[list[dict[str, Any]]]:
        """All or nothing."""
        try:
            with closing(self._connect()) as connection:
                if len(statements) > 1:
                    connection.execute("BEGIN IMMEDIATE")
                results = [
                    [dict(row) for row in connection.execute(s.sql, s.params).fetchall()]
                    for s in statements
                ]
                if connection.in_transaction:
                    connection.execute("COMMIT")
                return results
        except sqlite3.Error as e:
            raise error_from_message(str(e)) from e

    def apply_schema(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # It holds password hashes, transcripts and phone numbers: for its owner only.
        os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        self.path.chmod(0o600)
        try:
            with closing(self._connect()) as connection:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("BEGIN IMMEDIATE")
                for statement in schema_statements():
                    connection.execute(statement)

                def columns_of(table: str) -> set[str]:
                    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}

                for statement in column_upgrades(columns_of):
                    connection.execute(statement)
                connection.execute("COMMIT")
        except sqlite3.Error as e:
            raise error_from_message(str(e)) from e


class D1Backend:
    def __init__(self, account_id: str, database_id: str, token: str):
        self._url = f"{D1_API}/accounts/{account_id}/d1/database/{database_id}"
        self._client = httpx.Client(
            timeout=D1_TIMEOUT_SECONDS, headers={"Authorization": f"Bearer {token}"}
        )

    def _query(self, body: dict) -> list[list[dict[str, Any]]]:
        # A timeout or a 5xx does not mean the write was refused: callers must expect that.
        try:
            response = self._client.post(f"{self._url}/query", json=body)
            answer = response.json()
        except (httpx.HTTPError, ValueError) as e:  # ValueError here would read as "not found"
            raise DatabaseError(f"D1 could not be reached ({type(e).__name__}).") from e
        if not isinstance(answer, dict):
            raise DatabaseError(f"D1 returned an unreadable answer ({response.status_code}).")
        if response.status_code != 200 or not answer.get("success"):
            errors = answer.get("errors") or []
            message = "; ".join(str(error.get("message", "")) for error in errors)
            raise error_from_message(message or f"D1 returned {response.status_code}.")
        return [result.get("results") or [] for result in answer["result"]]

    def run(self, statement: Statement) -> list[dict[str, Any]]:
        return self._query({"sql": statement.sql, "params": list(statement.params)})[0]

    def batch(self, statements: list[Statement]) -> list[list[dict[str, Any]]]:
        return self._query(
            {"batch": [{"sql": s.sql, "params": list(s.params)} for s in statements]}
        )

    def apply_schema(self) -> None:
        for statement in schema_statements():
            self._query({"sql": statement})

        def columns_of(table: str) -> set[str]:
            return {row["name"] for row in self._query({"sql": f"PRAGMA table_info({table})"})[0]}

        for statement in column_upgrades(columns_of):
            self._query({"sql": statement})

    def close(self) -> None:
        self._client.close()


def create_backend(settings) -> SQLiteBackend | D1Backend:
    if settings.DB_BACKEND == "d1":
        missing = [name for name in D1_SETTINGS if not getattr(settings, name)]
        if missing:
            raise RuntimeError(f"DB_BACKEND=d1 needs {', '.join(missing)}.")
        return D1Backend(*(getattr(settings, name) for name in D1_SETTINGS))
    path = Path(settings.SQLITE_PATH).expanduser()
    return SQLiteBackend(path if path.is_absolute() else REPO_ROOT / path)
