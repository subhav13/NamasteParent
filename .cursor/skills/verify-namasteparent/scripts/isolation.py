"""Make a process unable to reach anything real. Import this before any application code.

It never reads `.env`, replaces every setting with a dummy, and blocks non-loopback network
connections, so a verification run cannot touch a database, place a call or call a model.
"""

import os
import socket
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
BACKEND = REPO / "backend"
LOOPBACK = {"localhost", "127.0.0.1", "::1", None}

# The harness's own account and secrets. Nothing outside a run accepts them.
USER_ID = "00000000-0000-4000-8000-000000000001"
EMAIL, PASSWORD = "verify@example.com", "verification-only-password"
CRON_SECRET = "verify-cron-secret"
JWT_SECRET = "verify-jwt-secret-of-at-least-32-characters"
WEBHOOK_SECRET = "verify-webhook-secret"


def isolate(overrides: dict[str, str], allow_hosts: tuple[str, ...] = ()) -> None:
    """`allow_hosts` names the only hosts beyond this machine that may be reached."""
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests"), str(BACKEND / "tests" / "voice")]
    os.environ["NLTK_DATA"] = str(BACKEND / "tests" / "fixtures" / "nltk_data")

    from pydantic_settings import DotEnvSettingsSource

    DotEnvSettingsSource._read_env_files = lambda self: {}
    required = {"CRON_SECRET": CRON_SECRET, "JWT_SECRET": JWT_SECRET}
    os.environ.update(required)
    import config

    for name in config.Settings.model_fields:
        os.environ.pop(name, None)
    os.environ.update(required | overrides)
    config.settings.__dict__.update(config.Settings().__dict__)

    connect, resolve = socket.socket.connect, socket.getaddrinfo
    allowed_addresses: set[str] = set()

    def guarded_connect(sock, address):
        if (sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOOPBACK
                and address[0] not in allowed_addresses):
            raise RuntimeError("Verification must not use the network.")
        return connect(sock, address)

    def guarded_resolve(host, *args, **kwargs):
        if host not in LOOPBACK and host not in allow_hosts:
            raise RuntimeError("Verification must not use the network.")
        answers = resolve(host, *args, **kwargs)
        if host in allow_hosts:
            allowed_addresses.update(answer[4][0] for answer in answers)
        return answers

    socket.socket.connect = guarded_connect
    socket.getaddrinfo = guarded_resolve
