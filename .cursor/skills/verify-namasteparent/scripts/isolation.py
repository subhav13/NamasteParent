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


def isolate(overrides: dict[str, str]) -> None:
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests"), str(BACKEND / "tests" / "voice")]
    os.environ["NLTK_DATA"] = str(BACKEND / "tests" / "fixtures" / "nltk_data")

    from pydantic_settings import DotEnvSettingsSource

    DotEnvSettingsSource._read_env_files = lambda self: {}
    required = {
        "SUPABASE_URL": "http://127.0.0.1:9",
        "SUPABASE_SECRET_KEY": "verify-secret-key",
        "SUPABASE_PUBLISHABLE_KEY": "verify-publishable-key",
        "CRON_SECRET": "verify-cron-secret",
    }
    os.environ.update(required)
    import config

    for name in config.Settings.model_fields:
        os.environ.pop(name, None)
    os.environ.update(required | overrides)
    config.settings.__dict__.update(config.Settings().__dict__)

    connect, resolve = socket.socket.connect, socket.getaddrinfo

    def guarded_connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOOPBACK:
            raise RuntimeError("Verification must not use the network.")
        return connect(sock, address)

    def guarded_resolve(host, *args, **kwargs):
        if host not in LOOPBACK:
            raise RuntimeError("Verification must not use the network.")
        return resolve(host, *args, **kwargs)

    socket.socket.connect = guarded_connect
    socket.getaddrinfo = guarded_resolve
