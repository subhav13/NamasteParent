"""One operator grant for this database. No automatic arming, recovery or refunds."""

import hmac
import json
import re
import secrets
from dataclasses import dataclass

from app import database
from app.db.query import Statement
from app.security.tokens import MIN_SECRET_LENGTH
from app.services import owner_enrollment
from app.utils.scheduling import within_calling_hours
from config import settings


class Refused(RuntimeError):
    """Never put the destination or configuration in the exception."""


@dataclass(frozen=True, repr=False)
class Attempt:
    owner: str
    version: int
    number: str
    nonce: str


def validate() -> None:
    if (
        not settings.OWNER_CALL_ONLY
        or not owner_enrollment.valid_config()
        or not settings.is_production
        or settings.IS_PULL_REQUEST is not False
        or not settings.OWNER_LIMITS_VERIFIED
        or settings.VOICE_AGENT_ENABLED
        or settings.registration_open
        or settings.GLOBAL_COMMUNICATIONS_STOP
        or settings.AGENT_DEBUG
        or not re.fullmatch("[0-9a-f]{40}", settings.RENDER_GIT_COMMIT)
        or settings.SPOKEN_SECOND_OPINION
        or settings.DB_BACKEND != "d1"
        or settings.VOICE_PROVIDER != "sarvam"
        or settings.SARVAM_LLM_BASE_URL != "https://api.sarvam.ai/v2"
        or settings.PIOPIY_SIGNALING_URL != "https://signaling.piopiy.com"
        or settings.EXPECTED_AGENT_ID != settings.AGENT_ID
        or len(settings.JWT_SECRET) < MIN_SECRET_LENGTH
        or settings.JWT_SECRET == settings.CRON_SECRET
    ):
        raise Refused()
    required = (settings.OWNER_ACCOUNT_ID, settings.AGENT_ID, settings.AGENT_TOKEN,
                settings.PIOPIY_API_TOKEN, settings.SARVAM_API_KEY)
    if not all(value and value.strip() for value in required):
        raise Refused()
    number = settings.OWNER_DESTINATION
    caller = settings.PIOPIY_CALLER_ID or ""
    if (
        not re.fullmatch(r"\+91[6-9][0-9]{9}", number)
        or not number.startswith(settings.allowed_phone_prefixes)
        or not re.fullmatch(r"[1-9][0-9]{6,14}", caller)
        or caller == number[1:]
    ):
        raise Refused()


def _binding(user: str, version: int, number: str) -> str:
    validate()
    if user != settings.OWNER_ACCOUNT_ID or number != settings.OWNER_DESTINATION:
        raise Refused()
    data = json.dumps(["owner-call-v1", settings.RENDER_GIT_COMMIT, user, version, number, settings.AGENT_ID,
                       settings.PIOPIY_CALLER_ID, settings.SARVAM_LLM_MODEL,
                       settings.SARVAM_TTS_MODEL, settings.SARVAM_STT_MODEL])
    return hmac.digest(settings.JWT_SECRET.encode(), data.encode(), "sha256").hex()


def _run(op: str, sql: str, *args: str) -> list[dict]:
    return database.backend().run(Statement(sql, args, "owner_call", op))


# Evaluate the stop, account status, password version and deadline inside the same write.
_ALLOWED = """
    EXISTS (SELECT 1 FROM system_controls WHERE id='communications' AND communications_stopped=0)
    AND EXISTS (SELECT 1 FROM users u JOIN user_credentials c ON u.id=c.user_id
                WHERE u.id=? AND u.deleted_at IS NULL AND c.token_version=?)
"""


def prepare(user: str, version: int, number: str) -> None:
    """One pending request. Only the protected console may approve it."""
    binding = _binding(user, version, number)
    deadline = settings.OWNER_ENROLLMENT_DEADLINE or "0"
    try:
        result = _run("prepare", f"""
            INSERT INTO owner_call(id,binding,expires,state,release_sha)
            SELECT 1, ?, min(unixepoch()+900, cutoff), 'PREPARED', ?
            FROM (SELECT coalesce(nullif(CAST(? AS INTEGER),0),unixepoch()+900) AS cutoff)
            WHERE cutoff>unixepoch()+75 AND {_ALLOWED} RETURNING id
        """, binding, settings.RENDER_GIT_COMMIT, deadline, user, str(version))
    except database.DatabaseError as exc:
        if exc.code == "23505":
            raise Refused() from None
        raise
    if not result:
        raise Refused()


def consume(user: str, version: int, number: str) -> Attempt:
    binding = _binding(user, version, number)
    attempt = Attempt(user, version, number, secrets.token_hex(24))
    if not within_calling_hours("Asia/Kolkata"):
        raise Refused()
    if not _run("consume", f"""
        UPDATE owner_call SET state='CONSUMED', attempt=?, claimed=unixepoch()
        WHERE id=1 AND state='ARMED' AND binding=? AND release_sha=? AND expires>unixepoch()+75
        AND {_ALLOWED} RETURNING id
    """, attempt.nonce, binding, settings.RENDER_GIT_COMMIT, user, str(version)):
        raise Refused()
    return attempt


def _attempt_check(attempt: Attempt, op: str, sql: str) -> bool:
    binding = _binding(attempt.owner, attempt.version, attempt.number)
    return bool(_run(
        op, sql, binding, settings.RENDER_GIT_COMMIT, attempt.nonce, attempt.owner, str(attempt.version)
    ))


def dispatch(attempt: Attempt) -> None:
    """Even replaying the same consumed capability cannot submit a second POST."""
    if not within_calling_hours("Asia/Kolkata") or not _attempt_check(attempt, "dispatch", f"""
        UPDATE owner_call SET state='DISPATCHED'
        WHERE id=1 AND state='CONSUMED' AND binding=? AND release_sha=? AND attempt=?
        AND claimed BETWEEN unixepoch()-15 AND unixepoch() AND expires>unixepoch()+60
        AND {_ALLOWED} RETURNING id
    """):
        raise Refused()


def active(attempt: Attempt) -> bool:
    return _attempt_check(attempt, "active", f"""
        SELECT id FROM owner_call WHERE id=1 AND state='DISPATCHED' AND binding=? AND release_sha=? AND attempt=?
        AND unixepoch()<min(expires,claimed+75) AND {_ALLOWED}
    """)


def stop(user: str) -> None:
    if not user or user != settings.OWNER_ACCOUNT_ID:
        raise Refused()
    disarm()


def disarm() -> None:
    # Works even with a missing grant, changed credentials, expired grant or active stop.
    # The tombstone also prevents a racing preparation from inserting a grant.
    _run("stop", """
        INSERT INTO owner_call(id,binding,expires,state) VALUES(1,'',0,'STOPPED')
        ON CONFLICT(id) DO UPDATE SET state='STOPPED', binding='', attempt=NULL, expires=0, release_sha=''
    """)


def disarmed() -> bool:
    return bool(_run("select", "SELECT id FROM owner_call WHERE id=1 AND state='STOPPED'"))
