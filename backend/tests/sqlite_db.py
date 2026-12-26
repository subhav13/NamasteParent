"""The real database layer for tests, with helpers to seed, read back and inject failures."""

import threading
from collections.abc import MutableMapping

from app.db.query import DatabaseError, Query, Statement, decode

KEYS = {"user_credentials": "user_id", "parent_dynamic_memory": "parent_id", "family_calls": "day"}


def db_error(code: str, message: str = "database error") -> DatabaseError:
    return DatabaseError(message, code)


class LiveRow(MutableMapping):
    """One stored row. Reading it asks the database again; assigning writes to it."""

    def __init__(self, backend, table: str, value: str):
        self._backend, self._table = backend, table
        self._key, self._value = KEYS.get(table, "id"), value

    def _read(self) -> dict:
        found = Query(self._backend, self._table).eq(self._key, self._value).execute().data
        if not found:
            raise LookupError(f"No {self._table} row {self._value}.")
        return found[0]

    def __getitem__(self, column):
        return self._read()[column]

    def __setitem__(self, column, value):
        Query(self._backend, self._table).update({column: value}).eq(
            self._key, self._value
        ).execute()

    def __delitem__(self, column):
        raise TypeError("A column cannot be removed.")

    def __iter__(self):
        return iter(self._read())

    def __len__(self):
        return len(self._read())


class Database:
    """Stands where the app's backend does, and passes everything through to a real one."""

    def __init__(self, backend):
        self.real = backend
        self.failures: list[list] = []
        self.lost: list[tuple] = []
        self._lock = threading.Lock()

    # --- what the app uses ---

    def run(self, statement: Statement):
        for failure in self.failures:
            if failure[:2] == [statement.table, statement.op] and failure[3] > 0:
                failure[3] -= 1
                raise failure[2]
        rows = self.real.run(statement)
        with self._lock:
            for entry in self.lost:
                if rows and entry[:2] == (statement.table, statement.op):
                    self.lost.remove(entry)
                    raise entry[2]
        return rows

    def batch(self, statements):
        return self.real.batch(statements)

    def apply_schema(self):
        self.real.apply_schema()

    # --- what tests use; these go straight to the database ---

    def add(self, table: str, values: dict) -> LiveRow:
        row = Query(self.real, table).insert(values).execute().data[0]
        return LiveRow(self.real, table, row[KEYS.get(table, "id")])

    def row(self, table: str, row_id: str) -> LiveRow:
        return LiveRow(self.real, table, row_id)

    def rows(self, table: str) -> list[LiveRow]:
        """In the order they were stored."""
        key = KEYS.get(table, "id")
        statement = Statement(f"SELECT {key} FROM {table} ORDER BY rowid", (), table, "select")
        return [LiveRow(self.real, table, decode(r)[key]) for r in self.real.run(statement)]

    def clear(self, table: str) -> None:
        self.real.run(Statement(f"DELETE FROM {table}", (), table, "delete"))

    def fail(self, table: str, op: str, error: Exception, times: int = 1) -> None:
        self.failures.append([table, op, error, times])

    def lose_response(self, table: str, op: str, error: Exception) -> None:
        """The next such write that changes a row is applied, but its caller sees `error`."""
        self.lost.append((table, op, error))
