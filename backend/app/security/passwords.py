"""Password hashing with scrypt, from the standard library."""

import asyncio
import base64
import hashlib
import hmac
import secrets
from concurrent.futures import ThreadPoolExecutor

# OWASP's scrypt setting for 16 MB of memory; about a quarter of a second for each hash.
N, R, P = 2**14, 8, 5
MAXMEM = 64 * 1024 * 1024
SALT_BYTES, KEY_BYTES = 16, 32
MIN_LENGTH, MAX_LENGTH = 8, 128

# Never on the event loop, where a call's audio runs, and only two at a time.
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="password")


def _encode(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=MAXMEM, dklen=KEY_BYTES
    )


# Checked when there is no such account, so that the answer takes just as long.
NO_ACCOUNT = f"scrypt${N}${R}${P}${_encode(bytes(SALT_BYTES))}${_encode(bytes(KEY_BYTES))}"


def hash_password_sync(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, N, R, P)
    return f"scrypt${N}${R}${P}${_encode(salt)}${_encode(key)}"


def verify_password_sync(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, key = stored.split("$")
        n, r, p = int(n), int(r), int(p)
        # The settings come from the database: bounded, so a bad row cannot stall the server.
        if scheme != "scrypt" or n > 2**17 or r > 16 or p > 10:
            return False
        expected = base64.b64decode(key, validate=True)
        actual = _derive(password, base64.b64decode(salt, validate=True), n, r, p)
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


async def hash_password(password: str) -> str:
    return await asyncio.get_running_loop().run_in_executor(_pool, hash_password_sync, password)


async def verify_password(password: str, stored: str) -> bool:
    return await asyncio.get_running_loop().run_in_executor(
        _pool, verify_password_sync, password, stored
    )
