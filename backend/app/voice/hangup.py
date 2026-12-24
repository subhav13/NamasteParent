"""Ends the phone call through the Piopiy REST API, at most once."""

import asyncio

from piopiy.voice.client import RestClient

from app.logger import logger
from config import settings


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
