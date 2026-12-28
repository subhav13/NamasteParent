"""The check-in tools: schemas and provider independent handlers."""

from datetime import UTC, datetime, timedelta

import pytz
from piopiy.adapters.schemas.function_schema import FunctionSchema
from piopiy.adapters.schemas.tools_schema import ToolsSchema
from piopiy.frames.frames import (
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
)
from piopiy.services.llm_service import FunctionCallParams, FunctionCallResultProperties

from app.logger import logger
from app.voice import spoken
from app.voice.heuristics import crosses_midnight, normalize_delay_minutes
from app.voice.session import CallSession, HouseLine

METRIC_TYPES = ("breakfast", "lunch", "dinner", "snacks", "meds", "mood", "sleep", "activity")
METRIC_STATUSES = ("confirmed", "skipped", "unavailable")

TOOLS = ToolsSchema(
    standard_tools=[
        FunctionSchema(
            name="report_health_metric",
            description=(
                "Record one check-in answer after the parent has answered it. "
                "Say your spoken reply in the same turn. Never invent an answer."
            ),
            properties={
                "metric_type": {"type": "string", "enum": list(METRIC_TYPES)},
                "status": {"type": "string", "enum": list(METRIC_STATUSES)},
                "details": {
                    "type": "string",
                    "description": "Short note of what the parent said, written in English.",
                },
            },
            required=["metric_type", "status"],
        ),
        FunctionSchema(
            name="schedule_busy_callback",
            description=(
                "Schedule a call back, only when the parent asks to be called later or cannot "
                "talk now. If they gave no time, ask when to call first. "
                "Not for a parent who has talked and is saying goodbye."
            ),
            properties={
                "delay_minutes": {"type": "integer", "description": "Minutes from now, 5 to 120."},
                "reason": {"type": "string", "description": "Why, written in English."},
            },
            required=["delay_minutes", "reason"],
        ),
        FunctionSchema(
            name="report_emergency",
            description=(
                "Call this at once if they may need help now: chest pain, trouble breathing, a "
                "fall, sudden weakness or thoughts of self harm. The app then tells them to call 112."
            ),
            properties={"reason": {"type": "string", "description": "What they said, written in English."}},
            required=["reason"],
        ),
        FunctionSchema(
            name="end_call",
            description="Hang up. Call this only after you have said goodbye in this conversation.",
            properties={"reason": {"type": "string", "description": "Why the call is ending."}},
            required=["reason"],
        ),
    ]
)


def record_metric(session: CallSession, metric_type: str, status: str, details: str = "") -> dict:
    if session.voicemail:
        return {"recorded": False, "error": "This is a recording, not the parent."}
    if metric_type not in METRIC_TYPES or status not in METRIC_STATUSES:
        return {"recorded": False, "error": "Unknown metric_type or status."}
    session.accepted_metrics[metric_type] = {"status": status, "details": str(details or "")}
    return {"recorded": True}


def callback_refusal(session: CallSession, delay_minutes: object, now: datetime) -> str | None:
    """Why no call back can be booked now, if it cannot."""
    if session.talk.emergency:
        return "Emergency follow-up takes priority."
    if session.voicemail:
        return "This is a recording, not the parent."
    if session.rescheduled_earlier_today:
        return "A call back was already arranged once today. Say you will talk tomorrow."
    try:
        zone = pytz.timezone(session.parent_context.get("timezone") or "Asia/Kolkata")
    except pytz.UnknownTimeZoneError:
        zone = pytz.UTC
    if crosses_midnight(now.astimezone(zone), normalize_delay_minutes(delay_minutes)):
        return "That is after midnight. Say you will talk tomorrow."
    return None


def schedule_callback(
    session: CallSession, delay_minutes: object, reason: str, now: datetime | None = None
) -> dict:
    now = now or datetime.now(UTC)
    if refusal := callback_refusal(session, delay_minutes, now):
        return {"scheduled": False, "error": refusal}
    delay = normalize_delay_minutes(delay_minutes)
    session.dynamic_reschedule = {
        "rescheduled_at": now.isoformat(),
        "scheduled_for": (now + timedelta(minutes=delay)).isoformat(),
        "delay_minutes": delay,
        "reason": str(reason or "parent is busy"),
    }
    return {"scheduled": True, "delay_minutes": delay}


def register_tools(llm, session: CallSession) -> None:
    """Attach the handlers to any LLM service that supports function calling."""

    async def reply(params: FunctionCallParams, result: dict, *, run_llm: bool) -> None:
        run_llm = run_llm or getattr(params.llm, "needs_tool_results", False)
        await params.result_callback(
            result, properties=FunctionCallResultProperties(run_llm=run_llm)
        )

    def spoke(params: FunctionCallParams) -> bool:
        # Words the spoken guard dropped were never heard. Where our lines answer the turn, they
        # are the reply, whatever the model wrote.
        if session.fixed_reply:
            return True
        return bool(getattr(params.llm, "turn_text", "").strip()) and not session.reply_emptied

    async def record(params: FunctionCallParams, result: dict, *, needs_reply: bool) -> None:
        # One turn can record several answers. Only the last one asks for the reply:
        # asking after each would make the assistant say it once per answer.
        session.open_tools -= 1
        session.reply_due = not session.fixed_reply and (session.reply_due or needs_reply)
        await reply(params, result, run_llm=session.reply_due and session.open_tools <= 0)

    async def report_health_metric(params: FunctionCallParams) -> None:
        args = params.arguments
        result = record_metric(
            session, args.get("metric_type"), args.get("status"), args.get("details", "")
        )
        # The model already replied aloud: running it again would make it speak twice.
        await record(params, result, needs_reply=not spoke(params))

    async def schedule_busy_callback(params: FunctionCallParams) -> None:
        args = params.arguments
        result = schedule_callback(session, args.get("delay_minutes"), args.get("reason", ""))
        # A refusal must be voiced even if the model already promised to call back.
        await record(params, result, needs_reply=not result["scheduled"] or not spoke(params))

    async def report_emergency(params: FunctionCallParams) -> None:
        session.talk.reported_emergency = True
        session.talk.emergency = True
        session.dynamic_reschedule = None
        await record(params, {"noted": True}, needs_reply=not spoke(params))

    async def end_call(params: FunctionCallParams) -> None:
        if session.fixed_reply:
            # The guard says goodbye, or a fixed line that must be heard first, and hangs up.
            await reply(params, {"ended": False, "note": "The app ends this call."}, run_llm=False)
            return
        if session.last_assistant_text.rstrip(" \"'”’)").endswith(("?", "？")):
            # An answer recorded in the same turn asks for the reply itself.
            alone = session.open_tools <= 0 and not session.reply_due
            session.reply_due = session.reply_due or not spoke(params)
            if not spoke(params):
                # It was an earlier turn's question. Refused twice, the model would only try again,
                # and the parent who answered it with a goodbye would hear nothing.
                session.last_assistant_text = ""
            await reply(
                params,
                {"ended": False, "error": "You just asked a question. Wait, or say goodbye first."},
                run_llm=alone and not spoke(params),
            )
            return
        start_grace = 1.5
        if session.open_tools > 0 or session.reply_due:
            start_grace = 5.0  # an answer recorded in this turn is still to be replied to
        elif not spoke(params) and not getattr(params.llm, "needs_tool_results", False):
            # The model often hangs up without a word, and does so again if told to say goodbye.
            line = spoken.for_parent(session.parent_context).goodbye
            for frame in (
                LLMFullResponseStartFrame(),
                HouseLine(line),
                LLMFullResponseEndFrame(),
            ):
                await params.llm.push_frame(frame)
        # An interruption cancels this handler here, so the call carries on.
        await session.speech.wait_until_finished(start_grace=start_grace)
        logger.info(f"[Voice] Ending call {session.call_id} at the assistant's request.")
        await reply(params, {"ended": True}, run_llm=False)
        await session.hang_up()
        await session.stop()

    llm.register_function(
        "report_health_metric", report_health_metric, cancel_on_interruption=False
    )
    llm.register_function(
        "schedule_busy_callback", schedule_busy_callback, cancel_on_interruption=False
    )
    llm.register_function("report_emergency", report_emergency, cancel_on_interruption=False)
    llm.register_function("end_call", end_call)
