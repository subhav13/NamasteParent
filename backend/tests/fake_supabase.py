"""In-memory stand-in for the parts of the Supabase client the backend uses."""

import copy
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from postgrest.exceptions import APIError

_EMBED = re.compile(r"(\w+)\(([^)]*)\)")


def api_error(code: str, message: str = "database error") -> APIError:
    return APIError({"code": code, "message": message, "hint": None, "details": None})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _comparable(value):
    if isinstance(value, str) and "T" in value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return value


_DEFAULTS = {
    "users": {"name": None, "email": None, "phone_number": None, "age": None, "gender": None,
              "deleted_at": None},
    "parents": {"is_active": True, "deleted_at": None, "paused_until": None, "next_call_at": None,
                "allow_audio_recording": None, "ad_hoc_calls_remaining": 5, "call_count": 0,
                "reschedule_count_this_week": 0, "reschedule_window_start": None,
                "child_name": "", "medical_context": "", "call_frequency": "daily",
                "timezone": "Asia/Kolkata"},
    "call_logs": {"status": "pending", "attempt_count": 1, "is_ad_hoc": False, "transcript": None,
                  "summary": None, "extracted_data": None, "recording_url": None,
                  "failure_reason": None, "next_retry_at": None},
    "parent_dynamic_memory": {"call_count": 0, "rolling_short_term_context": ""},
}


class FakeQuery:
    def __init__(self, db: "FakeSupabase", name: str):
        self.db, self.name = db, name
        self.op, self.payload, self.columns = "select", None, "*"
        self.filters, self.orders, self.limits = [], [], {}
        self.single = False
        self.conflict = None

    def select(self, columns: str = "*", **_):
        self.columns = columns
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def upsert(self, payload, on_conflict: str = "id"):
        self.op, self.payload, self.conflict = "upsert", payload, on_conflict.split(",")
        return self

    def _where(self, column, test):
        self.filters.append(lambda row: test(_comparable(row.get(column))))
        return self

    def eq(self, column, value):
        return self._where(column, lambda x: x == _comparable(value))

    def neq(self, column, value):
        return self._where(column, lambda x: x is not None and x != _comparable(value))

    def gt(self, column, value):
        return self._where(column, lambda x: x is not None and x > _comparable(value))

    def gte(self, column, value):
        return self._where(column, lambda x: x is not None and x >= _comparable(value))

    def in_(self, column, values):
        return self._where(column, lambda x: x in [_comparable(v) for v in values])

    def is_(self, column, value):
        assert value == "null"
        return self._where(column, lambda x: x is None)

    def order(self, column, desc: bool = False, foreign_table: str | None = None):
        self.orders.append((foreign_table, column, desc))
        return self

    def limit(self, count: int, foreign_table: str | None = None):
        self.limits[foreign_table] = count
        return self

    def maybe_single(self):
        self.single = True
        return self

    def _shape(self, rows, table):
        for foreign, column, desc in reversed(self.orders):
            if foreign == table:
                rows = sorted(rows, key=lambda r: str(r.get(column) or ""), reverse=desc)
        return rows[: self.limits[table]] if table in self.limits else rows

    def _embed(self, row):
        for child, _ in _EMBED.findall(self.columns):
            if child == "users":
                owners = [u for u in self.db.rows("users") if u["id"] == row["user_id"]]
                row["users"] = copy.deepcopy(owners[0]) if owners else None
            else:
                matches = [c for c in self.db.rows(child) if c["parent_id"] == row["id"]]
                matches = copy.deepcopy(self._shape(matches, child))
                one_to_one = child == "parent_dynamic_memory"
                row[child] = (matches[0] if matches else None) if one_to_one else matches
        return row

    def execute(self):
        self.db.raise_if_failing(self.name, self.op)
        matched = [r for r in self.db.rows(self.name) if all(f(r) for f in self.filters)]
        if self.op == "insert":
            payloads = self.payload if isinstance(self.payload, list) else [self.payload]
            data = [self.db.add(self.name, p) for p in payloads]
        elif self.op == "upsert":
            keys = self.conflict
            same = [r for r in self.db.rows(self.name)
                    if all(r.get(k) == self.payload.get(k) for k in keys)]
            if same:
                same[0].update(copy.deepcopy(self.payload))
                data = same
            else:
                data = [self.db.add(self.name, self.payload)]
        elif self.op == "update":
            for row in matched:
                row.update(copy.deepcopy(self.payload))
            data = matched
        else:
            data = self._shape(matched, None)
        for entry in self.db.lost:
            if entry[:2] == (self.name, self.op):
                self.db.lost.remove(entry)
                raise entry[2]
        data = [self._embed(copy.deepcopy(row)) for row in data]
        if self.single:
            return SimpleNamespace(data=data[0]) if data else None
        return SimpleNamespace(data=data)


class FakeSupabase:
    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.failures: list[tuple] = []
        self.lost: list[tuple] = []
        self.deleted_auth_users: list[str] = []
        self.auth = SimpleNamespace(
            admin=SimpleNamespace(delete_user=self.deleted_auth_users.append)
        )
        self.add("system_controls", {"id": "communications", "communications_stopped": False})

    def rows(self, name: str) -> list[dict]:
        return self.tables.setdefault(name, [])

    def row(self, name: str, row_id: str) -> dict:
        return next(r for r in self.rows(name) if r["id"] == row_id)

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

    def fail(self, table: str, op: str, error: Exception, times: int = 1) -> None:
        self.failures.append([table, op, error, times])

    def lose_response(self, table: str, op: str, error: Exception) -> None:
        """The next such write is applied, but its caller sees `error`."""
        self.lost.append((table, op, error))

    def raise_if_failing(self, table: str, op: str) -> None:
        for failure in self.failures:
            if failure[0] == table and failure[1] == op and failure[3] > 0:
                failure[3] -= 1
                raise failure[2]

    def add(self, name: str, values: dict) -> dict:
        row = {**_DEFAULTS.get(name, {}), "created_at": _now(), **copy.deepcopy(values)}
        if name != "parent_dynamic_memory":
            row.setdefault("id", str(uuid.uuid4()))
            if any(r["id"] == row["id"] for r in self.rows(name)):
                raise api_error("23505", "duplicate key")
        if name == "call_logs" and not any(
            p["id"] == row["parent_id"] for p in self.rows("parents")
        ):
            raise api_error("23503", "violates foreign key constraint")
        if name == "parents":
            active = [p for p in self.rows("parents") if p["is_active"]]
            if any(p["phone_number"] == row["phone_number"] for p in active):
                raise api_error("23505", "duplicate key")
            if sum(p["user_id"] == row["user_id"] for p in active) >= 4:
                raise api_error("23514", "A user may have a maximum of 4 parents.")
        self.rows(name).append(row)
        if name == "parents":
            self.rows("parent_dynamic_memory").append(
                {"parent_id": row["id"], "call_count": 0, "rolling_short_term_context": ""}
            )
        return row

    def rpc(self, name: str, params: dict):
        def execute():
            assert name == "increment_parent_call_count"
            for row in self.rows("parent_dynamic_memory"):
                if row["parent_id"] == params["p_parent_id"]:
                    row["call_count"] += 1
                    row["rolling_short_term_context"] = params["p_new_context"]
            return SimpleNamespace(data=None)

        return SimpleNamespace(execute=execute)
