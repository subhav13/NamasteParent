"""What happens once a voice session ends."""

import asyncio
import re
from collections.abc import Collection

from app import database
from app.logger import logger
from app.schemas import HealthReport
from app.services import call_notes, call_plan, doses, evidence, reminders
from app.services.call_manager import (
    ACTIVE_STATUSES,
    CALL_DROPPED,
    NOT_ANSWERED,
    PARENT_BUSY,
    RETRY_CHAIN_CANCELLED_KEY,
    TOO_SHORT,
    advance_next_call,
    fail_call_once,
    schedule_busy_callback_task,
)
from app.services.memory_service import condense_memory
from app.services.metrics_service import process_call_report, vitality_score
from app.services.recording_service import delete_recording
from app.services.summarize import apply_accepted_metrics, summarize_transcript
from app.utils.scheduling import parse_iso, to_local, utc_now
from app.voice.bounded import signal
from app.voice.heuristics import has_recording_refusal, is_carrier_recording

MIN_USER_WORDS = 3
NO_SUMMARY = "Call completed. An automatic summary is not available; see the transcript."
NOT_PROCESSED = "The call could not be processed."
FINAL_STATUSES = ("completed", "failed")


def _user_speech(transcript: str) -> str:
    return " ".join(
        line.split("User:", 1)[1].strip()
        for line in transcript.splitlines()
        if line.startswith("User:")
    )


def had_conversation(transcript: str, answers: dict) -> bool:
    """One recorded answer is enough. Without any, the parent must have said a few words."""
    speech = _user_speech(transcript)
    if is_carrier_recording(speech):
        return False
    return bool(answers) or len(speech.split()) >= MIN_USER_WORDS


def _answers(accepted_metrics: dict[str, dict] | None) -> dict[str, dict]:
    """"unavailable" means the question got no answer."""
    return {
        name: metric
        for name, metric in (accepted_metrics or {}).items()
        if metric.get("status") != "unavailable"
    }


async def _withdraw_recording(parent_id: str, call_id: str) -> None:
    """The parent said no: stop future recording and delete this one."""
    await database.with_retries(
        lambda: database.execute(
            database.table("parents").update({"allow_audio_recording": False}).eq("id", parent_id)
        )
    )
    log = await database.with_retries(lambda: database.get_call_log(call_id))
    url = (log or {}).get("recording_url")
    if url:
        if not await asyncio.to_thread(delete_recording, url):
            logger.warning(f"[PostCall] Provider deletion failed for call {call_id}.")
        await database.with_retries(
            lambda: database.update_call_log(call_id, {"recording_url": None})
        )


async def _claim(call_id: str, updates: dict) -> dict | None:
    """Move a live call to processing. None if something else has already closed it.

    Safe to repeat: the caller retries it.
    """
    claimed = await database.execute(
        database.table("call_logs")
        .update({**updates, "status": "processing"})
        .eq("id", call_id)
        .in_("status", ["pending", "in-progress"])
    )
    if claimed.data:
        return claimed.data[0]
    log = await database.get_call_log(call_id)
    # Our own write can land and still report an error, so a later attempt matches nothing.
    ours = log and log["status"] == "processing" and log.get("transcript") == updates["transcript"]
    return log if ours else None


async def _queue_callback(log: dict, parent_id: str, reschedule: dict) -> bool:
    try:
        return await schedule_busy_callback_task(
            parent_id,
            reschedule.get("delay_minutes", 30),
            reschedule.get("reason", "busy_callback"),
            is_ad_hoc=bool(log.get("is_ad_hoc")),
            originating_call_id=log["id"],
        )
    except Exception as e:
        logger.error(f"[PostCall] Callback scheduling failed ({type(e).__name__}).")
        return False


def _busy_result(reschedule: dict, queued: bool, transcript: str, answered: dict) -> dict:
    if not queued:
        return {
            "summary": "Parent was busy and the callback could not be scheduled.",
            "transcript": transcript,
        }
    return {
        "summary": f"Parent was busy. Calling back in {reschedule.get('delay_minutes', 30)} minutes.",
        "transcript": transcript,
        "extracted_data": {
            **answered,
            "dynamic_reschedule": reschedule,
            RETRY_CHAIN_CANCELLED_KEY: True,
            "retry_chain_cancelled_reason": "dynamic_reschedule",
            "retry_chain_cancelled_at": utc_now().isoformat(),
        },
    }


def _known_health(parent: dict) -> str:
    """The family's note, and the medicines they confirmed: those are not news to them."""
    today = to_local(utc_now(), parent.get("timezone")).date()
    names = reminders.medicine_names(parent.get("reminders") or [], today)
    known = [parent.get("medical_context") or "", f"Takes {', '.join(names)}." if names else ""]
    return " ".join(filter(None, known))


# A note is written in English, so the words that say something was taken are few.
_SAYS_TAKEN = re.compile(r"\b(took|taken|takes?|taking|swallow\w*|doses?|prescri\w*)\b", re.IGNORECASE)
_DESCRIPTIVE = ("mood", "sleep", "hydration_activity", "fluid_intake_mentioned", "social_isolation_check")


def _medicines_left_out(
    report: HealthReport, parent: dict, called_at, verified: Collection[doses.Dose]
) -> HealthReport:
    """A note's free text can say a dose was taken that nothing shows was. Unless every dose the
    call was about is verified, free text that speaks of a medicine or of taking something is not
    shown: the whole summary, since "she took it" leans on the sentence before it. The worries
    stay, whatever they say."""
    confirmed = parent.get("reminders") or []
    _, asked = doses.to_call(confirmed, called_at, parent.get("doses_asked") or [])
    if set(asked) <= set(verified) if asked else not call_plan.takes_medicines(parent):
        return report
    names = [r["title"] for r in confirmed if r.get("kind") == "medicine"]

    def speaks_of_it(text: str | None) -> bool:
        return bool(text) and bool(signal(text, names) or _SAYS_TAKEN.search(text))

    changes = {
        field: HealthReport.model_fields[field].default
        for field in _DESCRIPTIVE if speaks_of_it(getattr(report, field))
    }
    if speaks_of_it(report.summary):
        changes["summary"] = (f"Asha spoke with {parent.get('name') or 'your parent'}. "
                              "What is known of the medicines is shown below.")
    return report.model_copy(update=changes)


async def _save_completed(
    log: dict,
    parent: dict,
    transcript: str,
    accepted_metrics: dict[str, dict],
    verified: Collection[doses.Dose] = (),
) -> None:
    call_id, parent_id = log["id"], parent["id"]
    called_at = parse_iso(log.get("created_at")) or utc_now()
    try:
        report = await summarize_transcript(
            transcript,
            parent_name=parent.get("name", "the parent"),
            child_name=parent.get("child_name", ""),
            medical_context=_known_health(parent),
            accepted_metrics=accepted_metrics,
            language=parent.get("language"),
        )
        summarised = True
    except Exception as e:
        logger.warning(f"[PostCall] No summary for call {call_id} ({type(e).__name__}).")
        report = apply_accepted_metrics(HealthReport(), accepted_metrics)
        summarised = False

    local = to_local(called_at, parent.get("timezone"))
    report = call_plan.settle(report, local, parent, verified=verified)
    if not (summarised and report.summary):
        report.summary = NO_SUMMARY
    report = _medicines_left_out(report, parent, local, verified)
    report.vitality_score = vitality_score(report) if summarised else None
    refused = getattr(report, "explicit_recording_refusal", False)

    note = report.model_dump(mode="json")
    if evidence.wanted(transcript):
        note["evidence_pending"] = evidence.pending_mark()
    result = {
        "status": "completed",
        "transcript": transcript,
        "summary": report.summary,
        "extracted_data": note,
    }
    # "completed" is matched too, so a repeat of a write that already landed carries on.
    saved = await database.with_retries(
        lambda: database.execute(
            database.table("call_logs")
            .update(result)
            .eq("id", call_id)
            .in_("status", ["processing", "completed"])
        )
    )
    if not saved.data:
        return
    if refused:
        await _withdraw_recording(parent_id, call_id)

    if not log.get("is_ad_hoc"):
        await database.with_retries(lambda: advance_next_call(parent))
    count = (parent.get("call_count") or 0) + 1
    await database.with_retries(
        lambda: database.execute(
            database.table("parents").update({"call_count": count}).eq("id", parent_id)
        )
    )
    if summarised or accepted_metrics:
        await process_call_report(parent, report, called_at)
    if summarised:
        await condense_memory(parent, report.summary)
    # Neither holds up the other, and neither can fail the call.
    await asyncio.gather(
        evidence.after_call(saved.data[0]),
        call_notes.after_call(parent["user_id"], saved.data[0]),
    )


async def finalize_call(
    call_id: str,
    parent_context: dict,
    transcript: str,
    *,
    accepted_metrics: dict[str, dict],
    dynamic_reschedule: dict | None,
    voicemail: bool,
    assistant_failed: bool = False,
    verified: Collection[doses.Dose] = (),
) -> None:
    """Called once per finished session. Never raises and never drops the transcript."""
    transcript = transcript or ""
    # Nothing a recording "said" counts as the parent's answer.
    answers = {} if voicemail else _answers(accepted_metrics)
    verified = () if voicemail else verified
    # The line has just closed, so now is the time of the call.
    answered = call_plan.settle(
        apply_accepted_metrics(HealthReport(), answers),
        to_local(utc_now(), parent_context.get("timezone")),
        parent_context,
        heard_out=False,
        verified=verified,
    ).model_dump(mode="json", exclude_defaults=True)
    success = (
        not voicemail
        and not dynamic_reschedule
        and had_conversation(transcript, answers)
        # A call that broke down on our side and learnt nothing gets the normal retry.
        and not (assistant_failed and not answers)
    )
    callback_queued = False
    try:
        # What was said and answered is stored first, whatever the call turns out to be.
        first = {"transcript": transcript} | ({"extracted_data": answered} if answered else {})
        # The line is closed, so an outage can be waited out: a lost result rings the parent again.
        log = await database.with_retries(
            lambda: _claim(call_id, first), patience=database.OUTAGE_PATIENCE_SECONDS
        )
        if not log:
            log = await database.with_retries(lambda: database.get_call_log(call_id))
            # Already closed, for example by the ring timeout: keep what was said.
            if log and log["status"] in FINAL_STATUSES and transcript.strip():
                await database.update_call_log(call_id, {"transcript": transcript})
                if answered:
                    await process_call_report(parent_context, HealthReport(**answered))
            return

        parent_id = log["parent_id"]
        if answered and not success:  # a successful call saves them with its report
            await process_call_report(
                {**parent_context, "id": parent_id}, HealthReport(**answered)
            )
        if has_recording_refusal(_user_speech(transcript)):
            await _withdraw_recording(parent_id, call_id)

        if voicemail:
            await fail_call_once(
                call_id,
                {"summary": "Call went to voicemail or was unanswered."},
                reason=NOT_ANSWERED,
            )
        elif dynamic_reschedule:
            callback_queued = await _queue_callback(log, parent_id, dynamic_reschedule)
            # A callback replaces the retry chain, so there is no follow-up when one is queued.
            await fail_call_once(
                call_id,
                _busy_result(dynamic_reschedule, callback_queued, transcript, answered),
                reason=PARENT_BUSY if callback_queued else CALL_DROPPED,
                follow_up=not callback_queued,
            )
        elif success:
            # Re-read: consent or the schedule may have changed during the call.
            parent = await database.with_retries(lambda: database.get_parent_context(parent_id))
            await _save_completed(log, {**parent_context, **parent}, transcript, answers, verified)
        elif assistant_failed:
            await fail_call_once(
                call_id,
                {"summary": "The call could not be completed.", "transcript": transcript},
                reason=CALL_DROPPED,
            )
        else:
            await fail_call_once(
                call_id, {"summary": "Call was too short to be meaningful."}, reason=TOO_SHORT
            )
    except Exception as e:
        logger.error(f"[PostCall] Processing call {call_id} failed ({type(e).__name__}).")
        try:
            updates = {"summary": NOT_PROCESSED, "transcript": transcript}
            if success:
                # The call went well and only saving it failed: do not ring the parent again.
                await database.with_retries(
                    lambda: database.execute(
                        database.table("call_logs")
                        .update({**updates, "status": "completed"})
                        .eq("id", call_id)
                        .in_("status", list(ACTIVE_STATUSES))
                    )
                )
            else:
                await fail_call_once(
                    call_id,
                    updates,
                    ACTIVE_STATUSES,
                    reason=CALL_DROPPED,
                    follow_up=not callback_queued,
                )
        except Exception as inner:
            logger.error(f"[PostCall] Could not close call {call_id} ({type(inner).__name__}).")


async def abort_call(call_id: str, parent_id: str | None, reason: str) -> None:
    """A session that could not run. Marks the call failed. Never raises."""
    logger.warning(f"[PostCall] Aborting call {call_id} for parent {parent_id}: {reason}")
    try:
        await fail_call_once(
            call_id, {"summary": "The call could not be completed."}, reason=CALL_DROPPED
        )
    except Exception as e:
        logger.error(f"[PostCall] Abort of call {call_id} failed ({type(e).__name__}).")
