"""The three check-in tools: schemas and provider independent handlers."""

from datetime import UTC, datetime, timedelta

import pytz
from piopiy.adapters.schemas.function_schema import FunctionSchema
from piopiy.adapters.schemas.tools_schema import ToolsSchema
from piopiy.services.llm_service import FunctionCallParams, FunctionCallResultProperties

from app.logger import logger
from app.voice.heuristics import crosses_midnight, normalize_delay_minutes
from app.voice.session import CallSession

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
                "Schedule a call back when the parent is busy or asks to talk later. "
                "If they gave no time, ask when to call first."
            ),
            properties={
                "delay_minutes": {"type": "integer", "description": "Minutes from now, 5 to 120."},
                "reason": {"type": "string", "description": "Why, written in English."},
            },
            required=["delay_minutes", "reason"],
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


def schedule_callback(
    session: CallSession, delay_minutes: object, reason: str, now: datetime | None = None
) -> dict:
    if session.voicemail:
        return {"scheduled": False, "error": "This is a recording, not the parent."}
    if session.rescheduled_earlier_today:
        return {
            "scheduled": False,
            "error": "A call back was already arranged once today. Say you will talk tomorrow.",
        }
    now = now or datetime.now(UTC)
    try:
        zone = pytz.timezone(session.parent_context.get("timezone") or "Asia/Kolkata")
    except pytz.UnknownTimeZoneError:
        zone = pytz.UTC
    delay = normalize_delay_minutes(delay_minutes)
    if crosses_midnight(now.astimezone(zone), delay):
        return {
            "scheduled": False,
            "error": "That is after midnight. Say you will talk tomorrow.",
        }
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
        return bool(getattr(params.llm, "turn_text", "").strip())

    async def report_health_metric(params: FunctionCallParams) -> None:
        args = params.arguments
        result = record_metric(
            session, args.get("metric_type"), args.get("status"), args.get("details", "")
        )
        # The model already replied aloud: running it again would make it speak twice.
        await reply(params, result, run_llm=not spoke(params))

    async def schedule_busy_callback(params: FunctionCallParams) -> None:
        args = params.arguments
        result = schedule_callback(session, args.get("delay_minutes"), args.get("reason", ""))
        # A refusal must be voiced even if the model already promised to call back.
        await reply(params, result, run_llm=not result["scheduled"] or not spoke(params))

    async def end_call(params: FunctionCallParams) -> None:
        if session.last_assistant_text.rstrip(" \"'”’)").endswith(("?", "？")):
            await reply(
                params,
                {"ended": False, "error": "You just asked a question. Wait, or say goodbye first."},
                run_llm=not spoke(params),
            )
            return
        # An interruption cancels this handler here, so the call carries on.
        await session.speech.wait_until_finished()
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
    llm.register_function("end_call", end_call)
