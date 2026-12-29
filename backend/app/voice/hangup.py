"""Ends the phone call through the Piopiy REST API, at most once."""

import asyncio

import httpx
from piopiy.voice.client import RestClient
from piopiy.voice.validators import validate_hangup_request

from app.logger import logger
from config import settings


class OwnerHangup:
    """Share one REST request across tool, stop and timeout cleanup, even on failure."""

    def __init__(self, call_id: str):
        self.call_id = call_id
        self._request: asyncio.Task[bool] | None = None

    async def hang_up(self) -> bool:
        # No await before publishing the task on the session's event loop.
        if self._request is None:
            self._request = asyncio.create_task(self._send())
        return await asyncio.shield(self._request)

    async def _send(self) -> bool:
        payload = {"call_id": self.call_id, "cause": "NORMAL_CLEARING"}
        try:
            validate_hangup_request(payload)
            if not settings.PIOPIY_API_TOKEN:
                return False
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5) as client:
                response = await client.post(
                    "https://rest.piopiy.com/v3/voice/call/hangup",
                    headers={"Authorization": f"Bearer {settings.PIOPIY_API_TOKEN}"},
                    json=payload,
                )
                response.raise_for_status()
                # An HTTP acknowledgment alone cannot prove the phone disconnected.
                body = response.json() if response.content else {}
                return (
                    isinstance(body, dict)
                    and not body.get("error")
                    and body.get("success") is not False
                )
        except Exception:
            logger.error("Owner hangup unconfirmed. Check provider status.")
            return False


class HangupManager:
    def __init__(self, call_id: str):
        self.call_id = call_id
        self.confirmed = False
        self._lock = asyncio.Lock()

    async def hang_up(self) -> bool:
        # Shielded so a cancelled caller cannot lose the confirmation of a sent request.
        return await asyncio.shield(self._hang_up())

    async def _hang_up(self) -> bool:
        async with self._lock:
            if self.confirmed:
                return True
            try:
                client = RestClient(token=settings.AGENT_TOKEN)
                await asyncio.to_thread(
                    client.voice.hangup, call_id=self.call_id, cause="NORMAL_CLEARING"
                )
            except Exception as e:
                logger.error(f"[Voice] Hangup failed for call {self.call_id} ({type(e).__name__}).")
                return False
            self.confirmed = True
            return True
