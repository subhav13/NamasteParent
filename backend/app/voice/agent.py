"""Call lifecycle: the signaling connection and one session per phone call."""

import asyncio
import importlib

from piopiy.agent import Agent
from piopiy.transports.services.telecmi import TelecmiTransport

from app import database
from app import logger as app_logger
from app.logger import logger
from app.services import doses, questions
from app.utils.scheduling import local_day_start, utc_now
from app.voice.gemini_live_bot import build_gemini_pipeline
from app.voice.hangup import HangupManager
from app.voice.heuristics import already_rescheduled_today
from app.voice.sarvam_bot import build_sarvam_pipeline, transport_params
from app.voice.session import CallSession
from config import settings

MAX_CALL_SECONDS = 15 * 60
GREETING_DELAY_SECONDS = 0.5
BACKOFF_INITIAL_SECONDS = 5
BACKOFF_MAX_SECONDS = 60
OPEN_STATUSES = (None, "pending", "in-progress")

_agent: "SignalingAgent | None" = None
# Keeps finalisation tasks alive when the session that started them is cancelled.
_finishing: set[asyncio.Task] = set()


def resolve_provider() -> str:
    """Sarvam, whose every sentence can be checked, unless the owner chooses otherwise.

    Gemini Live makes sound itself, so nothing it says can be checked or kept off medicines. It is
    never chosen because a key is missing, and choosing it needs ALLOW_UNCHECKED_VOICE."""
    if settings.VOICE_PROVIDER == "gemini_live":
        if not settings.ALLOW_UNCHECKED_VOICE:
            raise RuntimeError(
                "Gemini Live's speech cannot be checked. Set VOICE_PROVIDER=sarvam, "
                "or ALLOW_UNCHECKED_VOICE=true to use it all the same."
            )
        if settings.GEMINI_API_KEY:
            return "gemini_live"
        if settings.SARVAM_API_KEY:
            logger.warning("[Voice] gemini_live has no API key. Using sarvam.")
            return "sarvam"
        raise RuntimeError("No voice provider key: set GEMINI_API_KEY or SARVAM_API_KEY.")
    if settings.SARVAM_API_KEY:
        return "sarvam"
    raise RuntimeError("No voice provider key: set SARVAM_API_KEY.")


def validate_voice_config() -> None:
    if not settings.AGENT_ID or not settings.AGENT_TOKEN:
        raise RuntimeError("AGENT_ID and AGENT_TOKEN are required to run the voice agent.")
    expected = settings.EXPECTED_AGENT_ID
    if expected and expected.split("@")[0] != settings.agent_uuid:
        raise RuntimeError("AGENT_ID does not match EXPECTED_AGENT_ID.")
    resolve_provider()


async def create_session(
    call_id: str,
    agent_id: str,
    from_number: str,
    to_number: str,
    metadata: dict | None = None,
    **kwargs,
) -> None:
    """Invoked by the Piopiy SDK for each call that reaches this agent."""
    metadata = metadata if isinstance(metadata, dict) else {}
    parent_id = metadata.get("parent_id")
    hangup = HangupManager(call_id)
    if not parent_id:
        logger.warning(f"[Voice] Rejecting call {call_id}: it was not placed by this service.")
        await hangup.hang_up()
        return
    await _Call(str(metadata.get("log_id") or call_id), parent_id, hangup).run()


class _Call:
    def __init__(self, log_id: str, parent_id: str, hangup: HangupManager):
        self.log_id = log_id
        self.parent_id = parent_id
        self.hangup = hangup
        self.session: CallSession | None = None
        self.failed = False
        self.already_finished = False

    async def run(self) -> None:
        try:
            await self._converse()
        except Exception as e:
            self.failed = True
            logger.error(f"[Voice] Session for call {self.log_id} failed ({type(e).__name__}).")
        finally:
            # Runs even when the SDK cancels the session.
            task = asyncio.create_task(self._conclude())
            _finishing.add(task)
            task.add_done_callback(_finishing.discard)
            await asyncio.shield(task)

    async def _converse(self) -> None:
        log = await database.with_retries(lambda: database.get_call_log(self.log_id))
        if not log or log.get("parent_id") != self.parent_id or log.get("status") not in OPEN_STATUSES:
            logger.warning(f"[Voice] Call {self.log_id} is unavailable for this parent; not talking.")
            self.already_finished = True
            return
        # Without the parent's details there is no conversation to have: this raises.
        context = await _load_parent_context(self.parent_id)
        if context.get("id") != self.parent_id:
            self.already_finished = True
            return
        await database.with_retries(
            lambda: database.update_call_log(self.log_id, {"status": "in-progress"})
        )
        await questions.mark_asked(context.get("questions") or [], self.log_id)
        session = CallSession(
            call_id=self.hangup.call_id,
            log_id=self.log_id,
            parent_context=context,
            rescheduled_earlier_today=await _rescheduled_today(context),
        )

        provider = resolve_provider()
        transport = TelecmiTransport(params=transport_params(provider))
        build = build_sarvam_pipeline if provider == "sarvam" else build_gemini_pipeline
        voice = build(session, transport)
        self.session = session
        session.hang_up = self.hangup.hang_up
        session.stop = voice.stop
        greeted = False

        @transport.event_handler("on_first_participant_joined")
        async def on_joined(*_):
            nonlocal greeted
            if not greeted:
                greeted = True
                await asyncio.sleep(GREETING_DELAY_SECONDS)
                await voice.greet()

        @transport.event_handler("on_participant_disconnected")
        async def on_left(*_):
            await voice.stop()

        @voice.task.event_handler("on_pipeline_error")
        async def on_error(_task, frame):
            if frame.fatal:
                self.failed = True

        async def limit_length():
            await asyncio.sleep(MAX_CALL_SECONDS)
            logger.warning(f"[Voice] Call {self.log_id} reached the maximum length.")
            await self.hangup.hang_up()
            await voice.stop()

        timer = asyncio.create_task(limit_length())
        try:
            await voice.run()
        finally:
            timer.cancel()

    async def _conclude(self) -> None:
        # Fallback: a finished or crashed pipeline must never leave the line open.
        await self.hangup.hang_up()
        if self.already_finished:
            return
        try:
            # Imported late: post-call processing pulls in the text models.
            post_call = importlib.import_module("app.services.post_call")
            session = self.session
            heard = session and any(line.startswith("User:") for line in session.transcript)
            if session is None or (self.failed and not heard and not session.talk.emergency):
                await post_call.abort_call(self.log_id, self.parent_id, "voice_session_failed")
                return
            talk = session.talk
            await post_call.finalize_call(
                self.log_id,
                session.parent_context,
                "\n".join(session.transcript),
                responded=talk.responded,
                medicine_context=talk.medicine_metric,
                emergency=talk.reported_emergency,
                precaution=talk.emergency and not talk.reported_emergency,
                accepted_metrics=session.accepted_metrics,
                dynamic_reschedule=session.dynamic_reschedule,
                voicemail=session.voicemail,
                assistant_failed=self.failed or session.assistant_failed,
            )
        except Exception as e:
            logger.error(f"[Voice] Could not close call {self.log_id} ({type(e).__name__}).")


async def _load_parent_context(parent_id: str) -> dict:
    context = dict(await database.with_retries(lambda: database.get_parent_context(parent_id)))
    try:
        memory = await database.get_parent_memory(parent_id)
        context["memory"] = memory.get("rolling_short_term_context") or ""
    except Exception as e:
        logger.warning(f"[Voice] No memory for this call ({type(e).__name__}).")
    try:
        context["reminders"] = await database.get_confirmed_reminders(parent_id)
    except Exception as e:
        logger.warning(f"[Voice] No medicine reminders for this call ({type(e).__name__}).")
    try:
        since = (utc_now() - doses.CARRY).isoformat()
        calls = await database.get_calls_since(parent_id, since)
        context["doses_asked"] = doses.asked_before(
            calls, context.get("reminders") or [], context.get("timezone")
        )
    except Exception as e:  # without it the call asks about every due dose again
        logger.warning(f"[Voice] Could not read earlier answers ({type(e).__name__}).")
    try:
        context["questions"] = await questions.for_call(parent_id, context.get("reminders"))
    except Exception as e:  # they stay waiting, for a later call
        logger.warning(f"[Voice] No family questions for this call ({type(e).__name__}).")
    context["today_metrics"] = await database.get_today_metrics(
        parent_id, context.get("timezone") or "Asia/Kolkata"
    )
    return context


async def _rescheduled_today(context: dict) -> bool:
    try:
        since = local_day_start(context.get("timezone")).isoformat()
        return already_rescheduled_today(await database.get_calls_since(context["id"], since))
    except Exception as e:
        logger.warning(f"[Voice] Could not check earlier call backs ({type(e).__name__}).")
        return False


class SignalingAgent(Agent):
    """The SDK agent, without its takeover of process signals and logging."""

    def __init__(self):
        super().__init__(
            agent_id=settings.AGENT_ID,
            agent_token=settings.AGENT_TOKEN,
            create_session=create_session,
            signaling_url=settings.PIOPIY_SIGNALING_URL,
            debug=settings.AGENT_DEBUG,
        )
        # The base class replaces every log sink: run the app's logging setup again.
        importlib.reload(app_logger)
        self.was_connected = False

    async def connect(self) -> None:
        # No signal handlers: the web server owns SIGINT and SIGTERM.
        await self.sio.connect(
            self.signaling_url,
            auth={"agent_id": self.agent_id, "token": self.agent_token},
        )
        self.was_connected = True
        logger.info("[Voice] Connected to signaling.")
        await self.sio.wait()


def is_agent_connected() -> bool:
    return bool(_agent and _agent.sio.connected)


async def start_agent() -> None:
    """Stay connected to signaling until cancelled."""
    global _agent
    delay = BACKOFF_INITIAL_SECONDS
    while True:
        _agent = None
        try:
            _agent = SignalingAgent()
            await _agent.connect()
        except asyncio.CancelledError:
            if _agent:
                await _agent.shutdown()
            raise
        except Exception as e:
            logger.error(f"[Voice] Signaling connection failed ({type(e).__name__}).")
        if _agent and _agent.was_connected:
            delay = BACKOFF_INITIAL_SECONDS
        logger.warning(f"[Voice] Reconnecting to signaling in {delay} s.")
        await asyncio.sleep(delay)
        delay = min(delay * 2, BACKOFF_MAX_SECONDS)
