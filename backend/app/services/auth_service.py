"""Accounts: creating them, checking passwords, and slowing down guessing."""

import time
import uuid
from collections import OrderedDict

from app import database
from app.security import passwords

WINDOW_SECONDS = 15 * 60
MAX_ATTEMPTS = 10
MAX_TRACKED = 10_000


class LoginLimiter:
    """At most MAX_ATTEMPTS wrong passwords for an email in WINDOW_SECONDS.

    Kept in memory: there is one server process, and a restart only forgives.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._attempts: OrderedDict[str, list[float]] = OrderedDict()

    def attempt(self, key: str) -> bool:
        """Count an attempt before the password is checked, so parallel guesses all count."""
        now = self.clock()
        recent = [at for at in self._attempts.pop(key, []) if now - at < WINDOW_SECONDS]
        allowed = len(recent) < MAX_ATTEMPTS
        if allowed:
            recent.append(now)
        self._attempts[key] = recent
        while len(self._attempts) > MAX_TRACKED:
            self._attempts.popitem(last=False)
        return allowed

    def clear(self, key: str) -> None:
        self._attempts.pop(key, None)

    def reset(self) -> None:
        self._attempts.clear()


limiter = LoginLimiter()


def create_account(email: str, password_hash: str, name: str | None = None) -> str:
    """The user and the password, together or not at all. Returns the new user id."""
    user_id = str(uuid.uuid4())
    database.backend().batch(
        [
            database.table("users")
            .insert({"id": user_id, "email": email, "name": name})
            .statement(),
            database.table("user_credentials")
            .insert({"user_id": user_id, "password_hash": password_hash})
            .statement(),
        ]
    )
    return user_id


async def check_password(email: str, password: str) -> dict | None:
    """The account, if the password is right for it."""
    account = await database.get_login(email)
    stored = account["password_hash"] if account else passwords.NO_ACCOUNT
    if not await passwords.verify_password(password, stored):
        return None
    return account if account and not account["deleted_at"] else None
