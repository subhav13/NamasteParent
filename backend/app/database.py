"""Supabase service-role client and the queries shared across the app.

The service role bypasses row level security, so every caller must check ownership.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from postgrest.exceptions import APIError
from supabase import Client, create_client

from app.logger import logger
from app.utils.scheduling import metrics_date, utc_now
from config import settings

# For the reads and writes a call cannot do without: enough to ride out a brief error.
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.5

T = TypeVar("T")

_supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)


def table(name: str):
    return _supabase.table(name)


def rpc(name: str, params: dict):
    return _supabase.rpc(name, params)


def auth_admin():
    return _supabase.auth.admin


async def execute(query):
    """Run a blocking query off the event loop."""
    return await asyncio.to_thread(query.execute)


async def with_retries(operation: Callable[[], Awaitable[T]]) -> T:
    """Run a critical read or idempotent write, trying a few times.

    `operation` must build a fresh query each time it is called.
    """
    for attempt in range(1, ATTEMPTS):
        try:
            return await operation()
        except ValueError:  # there is no such record: trying again cannot help
            raise
        except Exception as e:
            logger.warning(f"[Database] {type(e).__name__}; trying again.")
            await asyncio.sleep(RETRY_DELAY_SECONDS * attempt)
    return await operation()


def _first(response) -> dict[str, Any] | None:
    rows = response.data if response else None
    return rows[0] if rows else None


async def check_connection() -> None:
    try:
        await execute(table("parents").select("id").limit(1))
        logger.info("[Database] Supabase is reachable.")
    except Exception as e:
        logger.error(f"[Database] Connection check failed ({type(e).__name__}).")


async def get_parent_context(parent_id: str) -> dict[str, Any]:
    """The parent row with its owner nested under `users`."""
    try:
        response = await execute(
            table("parents").select("*, users(*)").eq("id", parent_id).maybe_single()
        )
    except APIError as e:
        if e.code == "22P02":  # not a UUID
            raise ValueError("Parent not found.") from e
        raise
    if not response or not response.data:
        raise ValueError("Parent not found.")
    return response.data


async def soft_delete_parents(column: str, value: str, deleted_by: str) -> None:
    await execute(
        table("parents")
        .update({"is_active": False, "deleted_at": utc_now().isoformat(), "deleted_by": deleted_by})
        .eq(column, value)
    )


async def get_parent_memory(parent_id: str) -> dict[str, Any]:
    response = await execute(
        table("parent_dynamic_memory").select("*").eq("parent_id", parent_id).maybe_single()
    )
    if not response or not response.data:
        raise ValueError("No memory row for this parent.")
    return response.data


async def get_today_metrics(parent_id: str, timezone_str: str = "Asia/Kolkata") -> dict | None:
    try:
        response = await execute(
            table("parent_daily_metrics")
            .select("*")
            .eq("parent_id", parent_id)
            .eq("date", metrics_date(timezone_str))
        )
    except Exception as e:
        logger.error(f"[Database] Could not read today's metrics ({type(e).__name__}).")
        return None
    return _first(response)


async def insert_pending_call_log(
    call_id: str, parent_id: str, attempt_count: int = 1, is_ad_hoc: bool = False
) -> None:
    """Raises on failure so callers can tell a missing parent from a transient error."""
    await execute(
        table("call_logs").insert(
            {
                "id": call_id,
                "parent_id": parent_id,
                "status": "pending",
                "attempt_count": attempt_count,
                "is_ad_hoc": is_ad_hoc,
            }
        )
    )


async def update_call_log(call_id: str, updates: dict[str, Any]) -> None:
    response = await execute(table("call_logs").update(updates).eq("id", call_id))
    if not response.data:
        logger.warning(f"[Database] No call log {call_id} to update.")


async def get_call_log(call_id: str) -> dict[str, Any] | None:
    return _first(await execute(table("call_logs").select("*").eq("id", call_id)))


async def get_parent_call_logs(parent_id: str, limit: int = 30) -> list[dict[str, Any]]:
    response = await execute(
        table("call_logs")
        .select("*")
        .eq("parent_id", parent_id)
        .order("created_at", desc=True)
        .limit(limit)
    )
    return response.data or []


async def get_calls_since(parent_id: str, since_iso: str) -> list[dict[str, Any]]:
    response = await execute(
        table("call_logs").select("*").eq("parent_id", parent_id).gte("created_at", since_iso)
    )
    return response.data or []
