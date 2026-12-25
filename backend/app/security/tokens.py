"""The signed token a signed-in browser sends with each request (JWT, HS256)."""

from datetime import datetime, timedelta, timezone

import jwt

from config import settings

ALGORITHM = "HS256"
ISSUER = "namasteparent"
LIFETIME = timedelta(days=7)
MIN_SECRET_LENGTH = 32


def _secret() -> str:
    if len(settings.JWT_SECRET) < MIN_SECRET_LENGTH:
        raise RuntimeError("JWT_SECRET is not set, or is too short.")
    return settings.JWT_SECRET


def issue(user_id: str, version: int, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    claims = {"sub": user_id, "ver": version, "iss": ISSUER, "iat": now, "exp": now + LIFETIME}
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM)


def read(token: str) -> tuple[str, int] | None:
    """The user id and token version, or None for a token this server should not accept."""
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],  # never the one the token names
            issuer=ISSUER,
            options={"require": ["sub", "ver", "iss", "iat", "exp"]},
        )
    except jwt.InvalidTokenError:
        return None
    return claims["sub"], claims["ver"]
