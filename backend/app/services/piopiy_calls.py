"""The only place that asks Piopiy to dial."""

import asyncio
from typing import Any

from app import database
from app.services.communications_guard import (
    ensure_communications_allowed,
    ensure_communications_allowed_sync,
)
from config import settings


class RetrySuperseded(Exception):
    """The origin ceased to be a failure before the reserved call was submitted."""


def _call_piopiy(token: str, call_options: dict[str, Any], retry_origin: str | None) -> dict[str, Any]:
    # Checked again here: the stop may have been set while the thread was queued.
    ensure_communications_allowed_sync()
    # piopiy-ai takes over the top-level `piopiy` package; the REST client lives here.
    from piopiy.voice.client import RestClient

    client = RestClient(token)
    if retry_origin:
        # Last read in the submission thread, after allowance and stop checks.
        origin = database.table("call_logs").select("parent_id,status").eq("id", retry_origin).execute().data
        if origin and (origin[0]["parent_id"] != call_options["variables"]["parent_id"]
                       or origin[0]["status"] != "failed"):
            raise RetrySuperseded
    response = client.ai.call(**call_options)
    return response if isinstance(response, dict) else {}


async def submit_piopiy_call(
    *,
    caller_id: str,
    to_number: str,
    agent_id: str,
    options: dict[str, Any],
    variables: dict[str, str],
    retry_origin: str | None = None,
) -> dict[str, Any]:
    await ensure_communications_allowed()
    if not settings.PIOPIY_API_TOKEN:
        raise RuntimeError("Piopiy API token is not configured.")
    call_options = {
        "caller_id": caller_id,
        "to_number": to_number,
        "agent_id": agent_id,
        "options": options,
        "variables": variables,
    }
    return await asyncio.to_thread(_call_piopiy, settings.PIOPIY_API_TOKEN, call_options, retry_origin)


async def place_parent_call(
    parent: dict[str, Any], log_id: str, *, is_ad_hoc: bool, attempt_count: int,
    retry_origin: str | None = None,
) -> dict[str, Any]:
    if not (settings.PIOPIY_API_TOKEN and settings.agent_uuid and settings.PIOPIY_CALLER_ID):
        raise ValueError("Piopiy credentials are not fully configured.")
    return await submit_piopiy_call(
        retry_origin=retry_origin,
        caller_id=settings.PIOPIY_CALLER_ID,
        to_number=parent["phone_number"].lstrip("+"),
        agent_id=settings.agent_uuid,
        options={
            # Recording needs an explicit yes; unknown means no.
            "record": parent.get("allow_audio_recording") is True,
            "ring_timeout_sec": 45,
        },
        variables={
            "parent_id": str(parent["id"]),
            "log_id": log_id,
            "is_ad_hoc": str(is_ad_hoc).lower(),
            "attempt_count": str(attempt_count),
        },
    )
