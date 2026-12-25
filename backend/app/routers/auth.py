"""Creating an account, signing in, and who is signed in."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.dependencies import get_current_user_id
from app.logger import logger
from app.schemas import AuthUser, Credentials, Registration, Session
from app.security import passwords, tokens
from app.services import auth_service
from config import settings

router = APIRouter(prefix="/auth", tags=["auth"])

UserId = Annotated[str, Depends(get_current_user_id)]


def _unavailable(error: database.DatabaseError) -> HTTPException:
    logger.error(f"[Auth] The database could not be used (code {error.code}).")
    return HTTPException(status_code=503, detail="Please try again in a moment.")


def _session(user_id: str, email: str, name: str | None, version: int) -> Session:
    return Session(
        access_token=tokens.issue(user_id, version),
        user=AuthUser(id=user_id, email=email, name=name),
    )


@router.post("/register", status_code=201)
async def register(payload: Registration) -> Session:
    if not settings.registration_open:
        raise HTTPException(status_code=403, detail="Sign-up is closed on this server.")
    password_hash = await passwords.hash_password(payload.password)
    try:
        user_id = await asyncio.to_thread(
            auth_service.create_account, payload.email, password_hash, payload.name
        )
    except database.DatabaseError as e:
        if e.code == "23505":
            raise HTTPException(
                status_code=409, detail="An account with this email already exists."
            ) from e
        raise _unavailable(e) from e
    return _session(user_id, payload.email, payload.name, 0)


@router.post("/login")
async def login(payload: Credentials) -> Session:
    if not auth_service.limiter.attempt(payload.email):
        raise HTTPException(
            status_code=429, detail="Too many attempts. Please try again in 15 minutes."
        )
    try:
        account = await auth_service.check_password(payload.email, payload.password)
    except database.DatabaseError as e:
        raise _unavailable(e) from e
    if not account:
        # The same answer for an unknown email and a wrong password.
        raise HTTPException(status_code=401, detail="Wrong email or password.")
    auth_service.limiter.clear(payload.email)
    return _session(account["id"], account["email"], account["name"], account["token_version"])


@router.get("/me")
async def me(user_id: UserId) -> AuthUser:
    try:
        response = await database.execute(
            database.table("users").select("id, email, name").eq("id", user_id)
        )
    except database.DatabaseError as e:
        raise _unavailable(e) from e
    if not response.data:
        raise HTTPException(status_code=404, detail="Account not found.")
    return AuthUser(**response.data[0])
