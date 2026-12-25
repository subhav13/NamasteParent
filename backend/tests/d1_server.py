"""A local server that imitates Cloudflare D1's REST query endpoint, over a SQLite file.

It holds callers to what D1 documents: string parameters, at most 100 of them, no transaction
statements, a batch that commits as one, and SQLite's messages in the error answer. It is a
stand-in: passing against it does not prove that D1 behaves the same.
"""

import json
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ACCOUNT, DATABASE, TOKEN = "standin-account", "standin-database", "standin-token"
MAX_PARAMS = 100
TRANSACTION_WORDS = ("BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE")


class Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def _run(path: Path, statements: list[dict]) -> list[dict]:
    for statement in statements:
        params = statement.get("params", [])
        if not all(isinstance(value, str) for value in params):
            raise Refused(400, "D1 takes string parameters only.")
        if len(params) > MAX_PARAMS:
            raise Refused(400, "too many SQL variables")
        if statement["sql"].lstrip().split(None, 1)[0].upper().rstrip(";") in TRANSACTION_WORDS:
            raise Refused(400, "D1 manages transactions itself.")
    try:
        with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE")
            results = []
            for statement in statements:
                cursor = connection.execute(statement["sql"], statement.get("params", []))
                rows = [dict(row) for row in cursor.fetchall()]
                results.append({"results": rows, "success": True, "meta": {}})
            connection.execute("COMMIT")
            return results
    except sqlite3.Error as e:
        raise Refused(400, f"{e}: SQLITE_ERROR") from e


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # the default of 5 drops connections made all at once


class D1StandIn:
    def __init__(self, path: Path | None = None, name: str = "namasteparent-verify"):
        self.path, self.name = path, name
        self.requests: list[dict] = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, status: int, result, errors: list[str]):
                body = json.dumps(
                    {
                        "success": not errors,
                        "errors": [{"code": 7500, "message": m} for m in errors],
                        "messages": [],
                        "result": result,
                    }
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _handle(self, work):
                prefix = f"/client/v4/accounts/{ACCOUNT}/d1/database/{DATABASE}"
                if not self.path.startswith(prefix):
                    return self._answer(404, None, ["No route for the URI"])
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self._answer(401, None, ["Authentication error"])
                try:
                    self._answer(200, work(self.path[len(prefix):]), [])
                except Refused as e:
                    self._answer(e.status, [], [e.message])

            def do_GET(self):
                self._handle(lambda rest: {"uuid": DATABASE, "name": stand_in.name})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stand_in.requests.append(body)
                self._handle(lambda rest: _run(stand_in.path, body.get("batch") or [body]))

        self._server = _Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/client/v4"

    def start(self) -> "D1StandIn":
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
