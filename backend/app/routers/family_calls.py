"""The family's own calls: the resolution, counted. The companion's calls are never in here."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.dependencies import check_subscription, get_current_user_id
from app.schemas import FamilyCalls
from app.services import parent_service
from app.utils.scheduling import to_local, utc_now

router = APIRouter(prefix="/parents", tags=["family calls"])

UserId = Annotated[str, Depends(get_current_user_id)]
# A few weeks, for the card's count of the last seven days.
KEPT_IN_VIEW_DAYS = 35


async def _owned(parent_id: str, user_id: str) -> tuple[dict, date]:
    """The parent, and today on their calendar."""
    parent = await parent_service.owned_parent(parent_id, user_id)
    return parent, to_local(utc_now(), parent.get("timezone")).date()


async def _calls(parent: dict, today: date) -> FamilyCalls:
    since = today - timedelta(days=KEPT_IN_VIEW_DAYS)
    days = await database.family_call_days(parent["id"], since.isoformat())
    return FamilyCalls(goal=parent["weekly_call_goal"], days=days)


def _check(day: date, today: date) -> str:
    if not today - timedelta(days=KEPT_IN_VIEW_DAYS) <= day <= today:
        raise HTTPException(status_code=422, detail="Pick a day from the last five weeks.")
    return day.isoformat()


@router.get("/{parent_id}/family-calls")
async def list_family_calls(parent_id: str, user_id: UserId) -> FamilyCalls:
    return await _calls(*await _owned(parent_id, user_id))


@router.put("/{parent_id}/family-calls/{day}", dependencies=[Depends(check_subscription)])
async def record_family_call(parent_id: str, day: date, user_id: UserId) -> FamilyCalls:
    parent, today = await _owned(parent_id, user_id)
    await database.add_family_call(parent_id, _check(day, today))
    return await _calls(parent, today)


@router.delete("/{parent_id}/family-calls/{day}")
async def remove_family_call(parent_id: str, day: date, user_id: UserId) -> FamilyCalls:
    parent, today = await _owned(parent_id, user_id)
    await database.remove_family_call(parent_id, _check(day, today))
    return await _calls(parent, today)
