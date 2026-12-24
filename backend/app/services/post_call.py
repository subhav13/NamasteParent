"""What happens once a voice session ends."""

import asyncio

from app import database
from app.logger import logger
from app.schemas import HealthReport
from app.services.call_manager import (
    ACTIVE_STATUSES,
    RETRY_CHAIN_CANCELLED_KEY,
    advance_next_call,
    fail_call_once,
    schedule_busy_callback_task,
)
from app.services.memory_service import condense_memory
from app.services.metrics_service import process_call_report, vitality_score
from app.services.recording_service import delete_recording
from app.services.summarize import apply_accepted_metrics, summarize_transcript
from app.utils.scheduling import utc_now
from app.voice.heuristics import has_recording_refusal

MIN_USER_WORDS = 3
NO_SUMMARY = "Call completed. An automatic summary is not available; see the transcript."
FINAL_STATUSES = ("completed", "failed")


def _user_speech(transcript: str) -> str:
    return " ".join(
        line.split("User:", 1)[1].strip()
        for line in transcript.splitlines()
        if line.startswith("User:")
    )


async def _withdraw_recording(parent_id: str, call_id: str) -> None:
    """The parent said no: stop future recording and delete this one."""
    await database.execute(
        database.table("parents").update({"allow_audio_recording": False}).eq("id", parent_id)
    )
    log = await database.get_call_log(call_id)
    url = (log or {}).get("recording_url")
    if url:
        if not await asyncio.to_thread(delete_recording, url):
            logger.warning(f"[PostCall] Provider deletion failed for call {call_id}.")
        await database.update_call_log(call_id, {"recording_url": None})


async def _schedule_callback(
    log: dict, parent_id: str, reschedule: dict, transcript: str
) -> None:
    delay = reschedule.get("delay_minutes", 30)
    try:
        scheduled = await schedule_busy_callback_task(
            parent_id,
            delay,
            reschedule.get("reason", "busy_callback"),
            is_ad_hoc=bool(log.get("is_ad_hoc")),
            originating_call_id=log["id"],
        )
    except Exception as e:
        logger.error(f"[PostCall] Callback scheduling failed ({type(e).__name__}).")
        scheduled = False
    if not scheduled:
        await fail_call_once(
            log["id"],
            {
                "summary": "Parent was busy and the callback could not be scheduled.",
                "transcript": transcript,
            },
        )
        return
    # The callback replaces the retry chain, so there is no follow-up here.
    await fail_call_once(
        log["id"],
        {
            "summary": f"Parent was busy. Calling back in {delay} minutes.",
            "transcript": transcript,
            "extracted_data": {
                "dynamic_reschedule": reschedule,
                RETRY_CHAIN_CANCELLED_KEY: True,
                "retry_chain_cancelled_reason": "dynamic_reschedule",
                "retry_chain_cancelled_at": utc_now().isoformat(),
            },
        },
        follow_up=False,
    )


async def _save_completed(
    log: dict,
    parent: dict,
    transcript: str,
    accepted_metrics: dict[str, dict],
) -> None:
    call_id, parent_id = log["id"], parent["id"]
    try:
        report = await summarize_transcript(
            transcript,
            parent_name=parent.get("name", "the parent"),
            child_name=parent.get("child_name", ""),
            medical_context=parent.get("medical_context", ""),
            accepted_metrics=accepted_metrics,
        )
        summarised = True
    except Exception as e:
        logger.warning(f"[PostCall] No summary for call {call_id} ({type(e).__name__}).")
        report = apply_accepted_metrics(HealthReport(), accepted_metrics)
        summarised = False

    report.summary = report.summary if summarised and report.summary else NO_SUMMARY
    report.vitality_score = vitality_score(report) if summarised else None
    refused = getattr(report, "explicit_recording_refusal", False)

    saved = await database.execute(
        database.table("call_logs")
        .update(
            {
                "status": "completed",
                "transcript": transcript,
                "summary": report.summary,
                "extracted_data": report.model_dump(mode="json"),
            }
        )
        .eq("id", call_id)
        .eq("status", "processing")
    )
    if not saved.data:
        return
    if refused:
        await _withdraw_recording(parent_id, call_id)

    if not log.get("is_ad_hoc"):
        await advance_next_call(parent)
    await database.execute(
        database.table("parents")
        .update({"call_count": (parent.get("call_count") or 0) + 1})
        .eq("id", parent_id)
    )
    if summarised or accepted_metrics:
        await process_call_report(parent, report)
    if summarised:
        await condense_memory(parent, report.summary)


async def finalize_call(
    call_id: str,
    parent_context: dict,
    transcript: str,
    *,
    accepted_metrics: dict[str, dict],
    dynamic_reschedule: dict | None,
    voicemail: bool,
    assistant_failed: bool = False,
) -> None:
    """Called once per finished session. Never raises and never drops the transcript."""
    transcript = transcript or ""
    try:
        claimed = await database.execute(
            database.table("call_logs")
            .update({"status": "processing", "transcript": transcript})
            .eq("id", call_id)
            .in_("status", ["pending", "in-progress"])
        )
        if not claimed.data:
            log = await database.get_call_log(call_id)
            # Already closed, for example by the ring timeout: keep what was said.
            if log and log["status"] in FINAL_STATUSES and transcript.strip():
                await database.update_call_log(call_id, {"transcript": transcript})
            return

        log = claimed.data[0]
        parent_id = log["parent_id"]
        speech = _user_speech(transcript)
        if has_recording_refusal(speech):
            await _withdraw_recording(parent_id, call_id)

        if voicemail:
            await fail_call_once(call_id, {"summary": "Call went to voicemail or was unanswered."})
        elif dynamic_reschedule:
            await _schedule_callback(log, parent_id, dynamic_reschedule, transcript)
        elif assistant_failed and not accepted_metrics:
            # Our fault and nothing learnt, so the normal retry should run.
            await fail_call_once(
                call_id,
                {"summary": "The call could not be completed.", "transcript": transcript},
            )
        elif len(speech.split()) < MIN_USER_WORDS:
            await fail_call_once(call_id, {"summary": "Call was too short to be meaningful."})
        else:
            # Re-read: consent or the schedule may have changed during the call.
            parent = await database.get_parent_context(parent_id)
            await _save_completed(
                log, {**parent_context, **parent}, transcript, accepted_metrics or {}
            )
    except Exception as e:
        logger.error(f"[PostCall] Processing call {call_id} failed ({type(e).__name__}).")
        try:
            await fail_call_once(
                call_id,
                {"summary": "The call could not be processed.", "transcript": transcript},
                ACTIVE_STATUSES,
            )
        except Exception as inner:
            logger.error(f"[PostCall] Could not close call {call_id} ({type(inner).__name__}).")


async def abort_call(call_id: str, parent_id: str | None, reason: str) -> None:
    """A session that could not run. Marks the call failed. Never raises."""
    logger.warning(f"[PostCall] Aborting call {call_id} for parent {parent_id}: {reason}")
    try:
        await fail_call_once(call_id, {"summary": "The call could not be completed."})
    except Exception as e:
        logger.error(f"[PostCall] Abort of call {call_id} failed ({type(e).__name__}).")
