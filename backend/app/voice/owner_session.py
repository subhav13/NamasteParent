"""A single short, synthetic Sarvam session, independent of family calls and recovery."""

import asyncio
import importlib
import logging

from piopiy.agent import Agent
from piopiy.transports.services.telecmi import TelecmiTransport

from app import logger as app_logger
from app.services import owner_call, piopiy_calls
from app.voice.hangup import HangupManager
from app.voice.sarvam_bot import build_sarvam_pipeline, transport_params
from app.voice.session import CallSession
from config import settings

_signaling = None


def connected() -> bool:
    return bool(_signaling and _signaling.connected)


class OwnerSession:
    def __init__(self, attempt: owner_call.Attempt):
        self.attempt = attempt
        self.ready = asyncio.Event()
        self.finished = asyncio.Event()
        self.admitted = False
        self.hangup: HangupManager | None = None

    def acknowledge(self, call_id: str) -> None:
        self.hangup = HangupManager(call_id)
        self.ready.set()

    async def join(self, call_id, agent_id, from_number, to_number, metadata=None):
        """The SDK may signal before REST returns. Only the matching receipt admits audio."""
        if (
            not isinstance(metadata, dict)
            or metadata.get("owner_attempt") != self.attempt.nonce
            or agent_id not in (settings.AGENT_ID, settings.agent_uuid)
            or from_number not in (settings.PIOPIY_CALLER_ID, "+" + settings.PIOPIY_CALLER_ID)
            or to_number not in (self.attempt.number, self.attempt.number[1:])
        ):
            return
        try:
            await asyncio.wait_for(self.ready.wait(), 6)
        except TimeoutError:
            return
        if self.admitted or self.finished.is_set() or call_id != self.hangup.call_id:
            return
        self.admitted = True  # no await between check and claim on this signaling loop
        try:
            if await asyncio.to_thread(owner_call.active, self.attempt):
                async with asyncio.timeout(45):
                    await self.converse()
        except Exception:
            app_logger.logger.error("Owner audio session failed.")
        finally:
            self.finished.set()

    async def converse(self):
        session = CallSession(
            call_id=self.hangup.call_id,
            log_id="owner-test",
            parent_context={"language": "hi-IN", "timezone": "Asia/Kolkata"},
        )
        transport = TelecmiTransport(params=transport_params("sarvam"))
        voice = build_sarvam_pipeline(session, transport, owner_test=True)
        session.hang_up = self.hangup.hang_up
        session.stop = voice.stop
        greeted = False

        @transport.event_handler("on_first_participant_joined")
        async def greet(*_):
            nonlocal greeted
            if not greeted:
                greeted = True
                await voice.greet()

        @transport.event_handler("on_participant_disconnected")
        async def disconnected(*_):
            self.finished.set()

        @voice.task.event_handler("on_pipeline_error")
        async def failed(*_):
            self.finished.set()

        await voice.run()

    async def run(self):
        global _signaling
        owner_call.validate()
        # The SDK logs malformed invitations verbatim and replaces the application's sinks.
        logging.getLogger("piopiy.agent").disabled = True
        agent = Agent(settings.AGENT_ID, settings.AGENT_TOKEN, self.join,
                      signaling_url=settings.PIOPIY_SIGNALING_URL, debug=False)
        importlib.reload(app_logger)
        # Transport diagnostics include participant identities and room names.
        app_logger.logger.disable("piopiy")
        agent.sio.reconnection = False
        _signaling = agent.sio
        try:
            async with asyncio.timeout(8):
                await agent.sio.connect(
                    agent.signaling_url,
                    auth={"agent_id": agent.agent_id, "token": agent.agent_token},
                )
            if not agent.sio.connected:
                raise owner_call.Refused()
            async with asyncio.timeout(60):
                self.acknowledge(await piopiy_calls.submit_owner_call(self.attempt))
                while agent.sio.connected and not self.finished.is_set():
                    async with asyncio.timeout(3):
                        if not await asyncio.to_thread(owner_call.active, self.attempt):
                            break
                    try:
                        await asyncio.wait_for(self.finished.wait(), 2)
                    except TimeoutError:
                        pass
        finally:
            self.finished.set()
            try:
                cleanup = [agent.shutdown()]
                if self.hangup is not None:
                    cleanup.append(self.hangup.hang_up())
                await asyncio.gather(*cleanup)
            finally:
                _signaling = None
