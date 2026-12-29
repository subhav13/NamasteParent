"""In-process replacement for Cloud Tasks and cron.

Timers live in memory. Retries and call backs are also stored on their call records, and the
minute tick starts a timer again for any that has none.
"""

import asyncio
import time

from fastapi import HTTPException

from app.logger import logger
from app.schemas import BusyCallbackRequest, RetryCallRequest, TimeoutMonitorRequest
from config import settings

RETRY_BACKOFF_SECONDS = (15, 30, 60)

_timers: dict[str, asyncio.Task] = {}


def _workers() -> dict:
    # Imported late: the workers themselves schedule tasks through this module.
    from app.services import call_workers

    return {
        "/api/calls/execute-retry": (call_workers.execute_retry, RetryCallRequest),
        "/api/calls/execute-busy-callback": (
            call_workers.execute_busy_callback,
            BusyCallbackRequest,
        ),
        "/api/calls/monitor-timeout": (call_workers.monitor_timeout, TimeoutMonitorRequest),
    }


async def _run(path: str, payload: dict, delay_seconds: float) -> None:
    await asyncio.sleep(delay_seconds)
    worker, model = _workers()[path]
    for backoff in (*RETRY_BACKOFF_SECONDS, None):
        try:
            await worker(model(**payload))
            return
        except HTTPException as e:
            if e.status_code < 500:
                logger.warning(f"[Scheduler] {path} rejected with {e.status_code}.")
                return
            failure = f"status {e.status_code}"
        except Exception as e:
            failure = type(e).__name__
        if backoff is None:
            logger.error(f"[Scheduler] Giving up on {path} ({failure}).")
            return
        logger.warning(f"[Scheduler] {path} failed ({failure}); retrying in {backoff}s.")
        await asyncio.sleep(backoff)


def schedule(path: str, payload: dict, delay_seconds: float, key: str) -> bool:
    """Run a worker later. A key that is still pending is not scheduled twice."""
    if settings.OWNER_CALL_ONLY:
        return False
    if path not in _workers():
        logger.error(f"[Scheduler] No worker for {path}.")
        return False
    if key in _timers and not _timers[key].done():
        return True
    task = asyncio.create_task(_run(path, payload, delay_seconds))
    _timers[key] = task
    task.add_done_callback(lambda done: _timers.get(key) is done and _timers.pop(key))
    return True


async def tick() -> None:
    """One minute's work: housekeeping first, then the calls that are due."""
    if settings.OWNER_CALL_ONLY:
        raise RuntimeError("Scheduler disabled during the owner test.")
    from app.services.call_manager import reset_monthly_allowance, resume_follow_ups
    from app.services.call_workers import recover_stuck_calls
    from app.services.due_calls import run_due_calls

    for job in (recover_stuck_calls, resume_follow_ups, reset_monthly_allowance, run_due_calls):
        try:
            await job()
        except Exception as e:
            logger.error(f"[Scheduler] {job.__name__} failed ({type(e).__name__}).")


async def run_forever() -> None:
    if settings.OWNER_CALL_ONLY:
        raise RuntimeError("Recovery disabled during the owner test.")
    from app.services.call_manager import resume_follow_ups
    from app.services.call_workers import recover_stuck_calls

    for job in (recover_stuck_calls, resume_follow_ups):
        try:
            await job()
        except Exception as e:
            logger.error(f"[Scheduler] Startup {job.__name__} failed ({type(e).__name__}).")
    while True:
        # Wake just after each minute starts. Ticks run one at a time.
        await asyncio.sleep(60 - time.time() % 60)
        await tick()


async def shutdown() -> None:
    tasks = list(_timers.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _timers.clear()
