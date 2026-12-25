#!/usr/bin/env python3
"""Serve the exported dashboard the way Cloudflare Pages routes it. For verification only.

`/dashboard` serves `dashboard.html`, an unknown path serves `404.html`, and the `/*` block of
`_headers` is added to every answer. A stand-in: it does not prove what Pages itself does.
"""

import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
ROOT = args.root.resolve()


def headers_for_everything() -> list[tuple[str, str]]:
    found, inside = [], False
    path = ROOT / "_headers"
    for line in path.read_text().splitlines() if path.exists() else []:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside = line.strip() == "/*"
        elif inside:
            name, _, value = line.strip().partition(":")
            found.append((name, value.strip()))
    return found


HEADERS = headers_for_everything()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def end_headers(self):
        for name, value in HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def send_head(self):
        wanted = unquote(urlsplit(self.path).path).strip("/")
        for name in (wanted or "index.html", f"{wanted}.html", f"{wanted}/index.html"):
            found = (ROOT / name).resolve()
            if found.is_relative_to(ROOT) and found.is_file() and found.name != "_headers":
                return self._send(found, 200)
        return self._send(ROOT / "404.html", 404)

    def _send(self, found: Path, status: int):
        self.send_response(status)
        self.send_header("Content-Type", self.guess_type(str(found)))
        self.send_header("Content-Length", str(found.stat().st_size))
        self.end_headers()
        return found.open("rb")


ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
