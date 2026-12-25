"""The signed-in family member's own profile."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.dependencies import get_current_user_id
from app.logger import logger
from app.schemas import UserProfile, UserProfileUpdate

router = APIRouter(prefix="/user", tags=["user"])

UserId = Annotated[str, Depends(get_current_user_id)]


async def _profile(user_id: str) -> dict:
    response = await database.execute(database.table("users").select("*").eq("id", user_id))
    if not response.data:  # deleted between the token check and here
        raise HTTPException(status_code=404, detail="Account not found.")
    return response.data[0]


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
        except database.DatabaseError as e:
            logger.error(f"[User] Profile update failed with database code {e.code}.")
            raise HTTPException(status_code=500, detail="Failed to update profile.") from e
        row = response.data[0]
    return UserProfile(**row)


@router.delete("/account", status_code=204)
async def delete_account(user_id: UserId) -> None:
    """One statement: parents, calls and notes go with the user, or nothing does."""
    try:
        await database.execute(database.table("users").delete().eq("id", user_id))
    except database.DatabaseError as e:
        logger.error(f"[User] Account deletion failed with database code {e.code}.")
        raise HTTPException(status_code=500, detail="Failed to delete account.") from e
