"""The global stop switch checked before any outbound call."""

import asyncio
from dataclasses import dataclass

from supabase import Client, create_client

from app.logger import logger
from config import settings


@dataclass(frozen=True)
class CommunicationsStatus:
    stopped: bool
    source: str


class CommunicationsStoppedError(RuntimeError):
    def __init__(self, status: CommunicationsStatus):
        super().__init__("Global communications stop is active.")
        self.status = status


def _fresh_service_client() -> Client:
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)


def _database_stopped() -> bool:
    response = (
        _fresh_service_client()
        .table("system_controls")
        .select("communications_stopped")
        .eq("id", "communications")
        .maybe_single()
        .execute()
    )
    row = response.data if response else None
    if not row:
        raise RuntimeError("The communications system control row is missing.")
    return bool(row["communications_stopped"])


def _has_live_provider_credentials() -> bool:
    return all((settings.PIOPIY_API_TOKEN, settings.AGENT_ID, settings.PIOPIY_CALLER_ID))


def get_communications_status_sync() -> CommunicationsStatus:
    """Read the control without caching, so a stop takes effect immediately."""
    if settings.GLOBAL_COMMUNICATIONS_STOP:
        return CommunicationsStatus(stopped=True, source="environment")
    try:
        return CommunicationsStatus(stopped=_database_stopped(), source="database")
    except Exception:
        fail_closed = settings.is_production or _has_live_provider_credentials()
        logger.error(
            "[CommunicationsGuard] Control read failed; "
            f"{'blocking' if fail_closed else 'allowing'} calls."
        )
        return CommunicationsStatus(stopped=fail_closed, source="database_unavailable")


def ensure_communications_allowed_sync() -> None:
    status = get_communications_status_sync()
    if status.stopped:
        raise CommunicationsStoppedError(status)


async def ensure_communications_allowed() -> None:
    await asyncio.to_thread(ensure_communications_allowed_sync)
