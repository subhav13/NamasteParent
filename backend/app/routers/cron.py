"""Endpoints for an external scheduler, protected by the cron secret."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException

from app.logger import logger
from app.security.compare import secret_matches
from app.services.call_manager import reset_monthly_allowance
from app.services.call_workers import recover_stuck_calls
from app.services.due_calls import run_due_calls
from config import settings


def require_cron_secret(x_cron_secret: Annotated[str | None, Header()] = None) -> None:
    if not secret_matches(x_cron_secret, settings.CRON_SECRET):
        logger.warning("[Cron] Rejected a request with a bad secret.")
        raise HTTPException(status_code=401, detail="Unauthorized")


router = APIRouter(prefix="/cron", tags=["cron"], dependencies=[Depends(require_cron_secret)])


@router.post("/trigger-daily-calls")
async def trigger_daily_calls() -> dict:
    # With Cloud Tasks nothing else closes a call whose session or timeout check was lost.
    try:
        await recover_stuck_calls()
    except Exception as e:
        logger.error(f"[Cron] Recovery sweep failed ({type(e).__name__}).")
    return await run_due_calls()


@router.post("/monthly-reset")
async def monthly_reset() -> dict:
    return {"status": "success", "reset_count": await reset_monthly_allowance(force=True)}
