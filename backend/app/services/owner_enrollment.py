"""One private enrollment. An existing account always uses its database password."""

import asyncio
import base64
import os
import re
import time
from uuid import UUID

from app import database
from app.db.query import DatabaseError, Statement
from app.schemas import Credentials, normalize_email
from app.security import passwords
from config import settings

MAX_WINDOW = 30 * 60
FIELDS = ("OWNER_ENROLLMENT_EMAIL", "OWNER_ENROLLMENT_VERIFIER", "OWNER_ENROLLMENT_DEADLINE")


def configured() -> bool:
    # Settings ignores empty env values. Even a blank saved key blocks normal startup.
    return any(getattr(settings, name) is not None or name in os.environ for name in FIELDS)


def valid_window() -> bool:
    deadline = settings.OWNER_ENROLLMENT_DEADLINE or ""
    now = int(time.time())
    return bool(re.fullmatch("[0-9]{10}", deadline) and now < int(deadline) <= now + MAX_WINDOW)


def valid_config() -> bool:
    if not configured():
        return True
    email = settings.OWNER_ENROLLMENT_EMAIL or ""
    verifier = settings.OWNER_ENROLLMENT_VERIFIER or ""
    if not valid_window() or len(verifier) > 128:
        return False
    try:
        account = UUID(settings.OWNER_ACCOUNT_ID)
        if account.version != 4 or str(account) != settings.OWNER_ACCOUNT_ID:
            return False
        if normalize_email(email) != email:
            return False
        scheme, n, r, p, salt, key = verifier.split("$")
        if (scheme, n, r, p) != ("scrypt", str(passwords.N), str(passwords.R), str(passwords.P)):
            return False
        for part, size in ((salt, passwords.SALT_BYTES), (key, passwords.KEY_BYTES)):
            raw = base64.b64decode(part, validate=True)
            if len(raw) != size or not any(raw) or base64.b64encode(raw).decode() != part:
                return False
    except ValueError:
        return False
    return True


def _insert(owner: str, email: str, verifier: str, deadline: str) -> None:
    # A failed CHECK aborts the whole batch. A zero-row INSERT could let the next
    # two writes proceed after expiration, a stop, or a case-insensitive collision.
    database.backend().batch([
        Statement("""
            INSERT INTO owner_enrollment(id)
            SELECT CASE WHEN CAST(? AS INTEGER) BETWEEN unixepoch()+1 AND unixepoch()+?
                AND NOT EXISTS (SELECT 1 FROM owner_call WHERE id=1)
                AND NOT EXISTS (SELECT 1 FROM users WHERE email=? COLLATE NOCASE)
                AND EXISTS (SELECT 1 FROM system_controls
                            WHERE id='communications' AND communications_stopped=0)
                THEN 1 ELSE 0 END
        """, (deadline, str(MAX_WINDOW), email), "owner_enrollment", "insert"),
        Statement("INSERT INTO users(id,email) VALUES(?,?)", (owner, email), "users", "insert"),
        Statement("INSERT INTO user_credentials(user_id,password_hash) VALUES(?,?)",
                  (owner, verifier), "user_credentials", "insert"),
    ])


async def login_version(credentials: Credentials) -> int | None:
    """Called only after rate limiting. Never accept an enrollment secret as a reset."""
    owner = settings.OWNER_ACCOUNT_ID
    rows = await asyncio.to_thread(database.backend().run, Statement(
        "SELECT c.password_hash, c.token_version FROM users u "
        "LEFT JOIN user_credentials c ON c.user_id=u.id AND u.email=? AND u.deleted_at IS NULL "
        "WHERE u.id=?",
        (credentials.email, owner), "users", "select",
    ))
    if rows:
        row = rows[0]
        allowed = bool(row["password_hash"]) and (
            not configured() or credentials.email == settings.OWNER_ENROLLMENT_EMAIL
        )
        stored = row["password_hash"] if allowed else passwords.NO_ACCOUNT
        valid = await passwords.verify_password(credentials.password, stored)
        return row["token_version"] if valid and allowed else None

    eligible = (
        credentials.email == settings.OWNER_ENROLLMENT_EMAIL
        and len(credentials.password) >= 16
        and valid_config()
    )
    verifier = settings.OWNER_ENROLLMENT_VERIFIER if eligible else passwords.NO_ACCOUNT
    if not await passwords.verify_password(credentials.password, verifier) or not eligible:
        return None
    try:
        await asyncio.to_thread(_insert, owner, credentials.email, verifier,
                                settings.OWNER_ENROLLMENT_DEADLINE)
    except DatabaseError as exc:
        if exc.code in ("23505", "23514"):
            return None
        raise
    return 0
