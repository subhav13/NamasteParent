"""Shared FastAPI dependencies. There is deliberately no way to switch authentication off."""

import asyncio
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from supabase import create_client

from app import database
from app.logger import logger
from app.security.compare import secret_matches
from config import settings


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired token. Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized()
    return token.strip()


def _token_rejected(error: Exception) -> bool:
    """True only when the auth service looked at the token and said no."""
    status = getattr(error, "status", None)
    return isinstance(status, int) and 400 <= status < 500 and status not in (408, 429)


def _fetch_auth_user(token: str):
    client = create_client(settings.SUPABASE_URL, settings.SUPABASE_PUBLISHABLE_KEY)
    return client.auth.get_user(token)


async def get_current_user_id(authorization: Annotated[str | None, Header()] = None) -> str:
    """Validate the Supabase JWT and reject soft-deleted users."""
    token = _bearer(authorization)
    if not settings.SUPABASE_PUBLISHABLE_KEY:
        logger.error("[Auth] SUPABASE_PUBLISHABLE_KEY is not configured.")
        raise HTTPException(status_code=500, detail="Auth is not configured on the server.")
    try:
        response = await asyncio.to_thread(_fetch_auth_user, token)
        if not response or not response.user:
            raise _unauthorized()
        user_id = str(response.user.id)
        row = await database.execute(
            database.table("users").select("deleted_at").eq("id", user_id).maybe_single()
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"[Auth] Token validation failed ({type(e).__name__}).")
        if _token_rejected(e):
            raise _unauthorized() from e
        # An outage must not look like a bad token: the dashboard signs out on a 401.
        raise HTTPException(
            status_code=503, detail="Sign-in could not be checked. Please try again."
        ) from e
    if row and row.data and row.data.get("deleted_at"):
        raise _unauthorized()
    return user_id


def oidc_audience() -> str:
    return settings.GCP_OIDC_AUDIENCE or settings.APP_URL.rstrip("/")


async def verify_cloud_tasks_token(
    authorization: Annotated[str | None, Header()] = None,
    x_cron_secret: Annotated[str | None, Header()] = None,
) -> None:
    """Guard the worker endpoints.

    With the local scheduler nothing needs to call them over HTTP, so only the cron secret
    is accepted. With Cloud Tasks a Google OIDC token from the service account is required.
    """
    if settings.SCHEDULER_BACKEND == "local":
        if not secret_matches(x_cron_secret, settings.CRON_SECRET):
            raise HTTPException(status_code=401, detail="Unauthorized")
        return

    if not settings.SERVICE_ACCOUNT_EMAIL:
        logger.error("[Auth] SERVICE_ACCOUNT_EMAIL is not configured.")
        raise HTTPException(status_code=500, detail="Task authentication is not configured.")
    token = _bearer(authorization)
    try:
        claim = await asyncio.to_thread(
            id_token.verify_oauth2_token, token, google_requests.Request(), oidc_audience()
        )
    except Exception as e:
        logger.warning(f"[Auth] Invalid Cloud Tasks token ({type(e).__name__}).")
        raise HTTPException(status_code=401, detail="Unauthorized") from e
    if claim.get("email") != settings.SERVICE_ACCOUNT_EMAIL:
        logger.warning("[Auth] Cloud Tasks token is from an unexpected account.")
        raise HTTPException(status_code=401, detail="Unauthorized")


async def check_subscription(user_id: Annotated[str, Depends(get_current_user_id)]) -> None:
    """Stub that always allows; a place to add per-user limits."""
