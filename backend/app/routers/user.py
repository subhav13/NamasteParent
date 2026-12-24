"""The signed-in family member's own profile."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from postgrest.exceptions import APIError

from app import database
from app.dependencies import get_current_user_id
from app.logger import logger
from app.schemas import UserProfile, UserProfileUpdate
from app.utils.scheduling import utc_now

router = APIRouter(prefix="/user", tags=["user"])

UserId = Annotated[str, Depends(get_current_user_id)]


async def _profile(user_id: str) -> dict:
    response = await database.execute(database.table("users").select("*").eq("id", user_id))
    if response.data:
        return response.data[0]
    # The sign-up trigger normally creates the row.
    created = await database.execute(database.table("users").upsert({"id": user_id}))
    return created.data[0]


@router.get("/profile")
async def get_profile(user_id: UserId) -> UserProfile:
    return UserProfile(**await _profile(user_id))


@router.patch("/profile")
async def update_profile(payload: UserProfileUpdate, user_id: UserId) -> UserProfile:
    changes = payload.model_dump(exclude_unset=True)
    row = await _profile(user_id)
    if changes:
        try:
            response = await database.execute(
                database.table("users").update(changes).eq("id", user_id)
            )
        except APIError as e:
            logger.error(f"[User] Profile update failed with database code {e.code}.")
            raise HTTPException(status_code=500, detail="Failed to update profile.") from e
        row = response.data[0]
    return UserProfile(**row)


@router.delete("/account", status_code=204)
async def delete_account(user_id: UserId) -> None:
    try:
        await database.soft_delete_parents("user_id", user_id, user_id)
        await database.execute(
            database.table("users")
            .update({"deleted_at": utc_now().isoformat(), "deleted_by": user_id})
            .eq("id", user_id)
        )
        await asyncio.to_thread(database.auth_admin().delete_user, user_id)
    except Exception as e:
        logger.error(f"[User] Account deletion failed ({type(e).__name__}).")
        raise HTTPException(status_code=500, detail="Failed to delete account.") from e
