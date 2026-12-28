"""What happens once a voice session ends."""

import asyncio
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
from app.services.summarize import apply_accepted_metrics, has_medicine_metric, summarize_transcript
from app.services.urgency import Disposition, analyze, urgent_signal
from app.utils.scheduling import parse_iso, to_local, utc_now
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


async def _claim(call_id: str, parent_id: str, updates: dict, *, emergency: bool = False) -> dict | None:
    """Move a live call to processing. None if something else has already closed it.

    Safe to repeat: the caller retries it.
    """
    # A failure callback may have won the first write. Only an explicit emergency
    # can supersede it. Invalidate the retry in the same conditional write.
    allowed = ["pending", "in-progress"]
    if emergency:
        allowed.append("failed")
        updates = {**updates, "failure_reason": None, "next_retry_at": None}
    claimed = await database.execute(
        database.table("call_logs")
        .update({**updates, "status": "processing"})
        .eq("id", call_id)
        .eq("parent_id", parent_id)
        .in_("status", allowed)
    )
    if claimed.data:
        return claimed.data[0]
    log = await database.get_call_log(call_id)
    # Our own write can land and still report an error, so a later attempt matches nothing.
    ours = (
        log and log["parent_id"] == parent_id and log["status"] == "processing"
        and log.get("transcript") == updates["transcript"]
    )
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


_GRADE_WORDS = {1: "very poor", 2: "poor", 3: "okay", 4: "good", 5: "very good"}
_MEALS = ("breakfast_items", "lunch_items", "dinner_items", "snacks_items")
_DESCRIPTIVE = ("mood", "sleep", "hydration_activity", "fluid_intake_mentioned", "social_isolation_check")


# Only whole facts in this vocabulary may be copied from a medicine note. Other
# concerns retain their own follow-up signal without guessing what was reported.
_CONCERNS = {
    "knee pain", "mild knee pain", "left knee pain", "right knee pain", "difficulty climbing stairs",
    "difficulty walking", "back pain", "fever", "headache", "weakness", "fatigue",
    "chest pain", "severe dizziness", "dizziness", "fall", "trouble breathing",
    "low blood sugar", "knee pain since morning", "knee pain since yesterday",
}
_FOOD = set("eaten poha idli dosa dal rice roti chapati sabzi tea coffee curd milk bread toast fruit "
            "banana apple eggs egg oats porridge upma khichdi vegetables soup water paratha".split())
_FOOD.update({"tea without sugar", "breakfast", "lunch", "dinner", "snacks", "not specified"})
_DESCRIPTIONS = set(_GRADE_WORDS.values()) | {
    "unknown", "happy", "sad", "cheerful", "tired", "calm", "slept well",
    "poor, took two hours to fall asleep", "takes a walk alone",
}


def safe_concerns(entries: list[str]) -> list[str]:
    result = []
    for entry in entries:
        fact = entry.strip().rstrip(".")
        if fact.casefold() in _CONCERNS:
            result.append(fact)
        else:
            result.append(call_notes.URGENT if urgent_signal(entry) else call_notes.FOLLOW_UP)
    return result


def _from_the_fields(report: HealthReport, name: str) -> str:
    """A summary the app writes itself, from what the note holds in fields of their own."""
    said = [f"Asha spoke with {name}."]
    worries = dict.fromkeys([*report.concerns, *report.mobility_issues])
    if worries:
        said.append(f"Worries: {'; '.join(worries)}.")
    for field in _MEALS:
        if items := getattr(report, field):
            said.append(f"{field.partition('_')[0].title()}: {', '.join(items)}.")
    if report.skipped_meals:
        said.append(f"Skipped: {', '.join(report.skipped_meals)}.")
    for label, score in (("Sleep", report.sleep_score), ("Mood", report.mood_score)):
        if grade := _GRADE_WORDS.get(score):
            said.append(f"{label}: {grade}.")
    said.append(call_notes.UNVERIFIED)
    return " ".join(said)


def _medicines_left_out(
    report: HealthReport, parent: dict, *, medical: bool = False, alert: str = ""
) -> HealthReport:
    """Keep typed facts and replace free narrative wherever medicines could be inferred."""
    confirmed = parent.get("reminders") or []
    names = [r["title"] for r in confirmed if r.get("kind") == "medicine"]

    if not (
        alert or call_notes.URGENT in report.concerns or call_notes.FOLLOW_UP in report.concerns
        or medical or names or call_plan.takes_medicines(parent) or report.medicine_answers
        or report.medicine_status != "unknown"
        or call_notes.medicine_text(" ".join(map(str, report.model_dump().values())), names)
    ):
        return report

    def unnamed(entries: list[str]) -> list[str]:
        return [entry for entry in entries
                if entry.casefold() in _FOOD and not call_notes.medicine_text(entry, names)]

    changes = {field: unnamed(getattr(report, field)) for field in _MEALS}
    changes["skipped_meals"] = unnamed(report.skipped_meals)
    changes["mobility_issues"] = safe_concerns(report.mobility_issues)
    changes["concerns"] = safe_concerns(report.concerns)
    changes |= {
        field: HealthReport.model_fields[field].default
        for field in _DESCRIPTIVE if (getattr(report, field) or "").casefold() not in _DESCRIPTIONS
    }
    represented = changes["concerns"] + changes["mobility_issues"]
    summary = analyze(report.summary)
    if summary.disposition == Disposition.URGENT and not any(
        text == call_notes.URGENT or urgent_signal(text) for text in represented
    ):
        changes["concerns"].insert(0, call_notes.URGENT)
    elif not represented and summary.disposition == Disposition.FOLLOW_UP:
        changes["concerns"].append(call_notes.FOLLOW_UP)
    if alert:
        changes["concerns"].insert(0, alert)
    report = report.model_copy(update=changes)
    if report.summary != NO_SUMMARY or report.concerns or report.mobility_issues:
        report.summary = _from_the_fields(report, parent.get("name") or "your parent")
    else:
        report.summary = f"{NO_SUMMARY} {call_notes.UNVERIFIED}"
    return report


async def _save_completed(
    log: dict,
    parent: dict,
    transcript: str,
    accepted_metrics: dict[str, dict],
    responded: Collection[doses.Dose] = (),
    alert: str = "",
    medicine_context: bool = False,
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
    # Inspect the source before settlement drops an unsupported positive claim.
    medical = bool(medicine_context or report.medicine_answers or report.medicines_taken or report.medicine_status != "unknown"
                   or call_notes.medicine_text(transcript))
    report = call_plan.settle(report, local, parent, responded=responded)
    if not (summarised and report.summary):
        report.summary = NO_SUMMARY
    report = _medicines_left_out(report, parent, medical=medical, alert=alert)
    report.vitality_score = vitality_score(report) if summarised or alert else None
    refused = getattr(report, "explicit_recording_refusal", False)

    note = report.model_dump(mode="json")
    if alert == call_notes.EMERGENCY:
        note[RETRY_CHAIN_CANCELLED_KEY] = True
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
            .eq("parent_id", parent_id)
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
    if summarised or alert or accepted_metrics:
        await process_call_report(parent, report, called_at)
    if summarised or alert:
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
    responded: Collection[doses.Dose] = (),
    emergency: bool = False,
    precaution: bool = False,
    medicine_context: bool = False,
) -> None:
    """Called once per finished session. Never raises and never drops the transcript."""
    transcript = transcript or ""
    # Nothing a recording "said" counts as the parent's answer.
    medicine_context = medicine_context or has_medicine_metric(accepted_metrics)
    answers = {} if voicemail else _answers(accepted_metrics)
    responded = () if voicemail else responded
    # The line has just closed, so now is the time of the call.
    answered = call_plan.settle(
        apply_accepted_metrics(HealthReport(), answers),
        to_local(utc_now(), parent_context.get("timezone")),
        parent_context,
        heard_out=False,
        responded=responded,
    )
    answered = _medicines_left_out(answered, parent_context, medical=medicine_context).model_dump(mode="json", exclude_defaults=True)
    answered.pop("summary", None)
    alert = call_notes.EMERGENCY if emergency else call_notes.PRECAUTION if precaution else ""
    if alert:
        dynamic_reschedule = None
        answered.setdefault("concerns", []).insert(0, alert)
        if emergency:
            answered[RETRY_CHAIN_CANCELLED_KEY] = True
    success = bool(alert) or (
        not voicemail
        and not dynamic_reschedule
        and had_conversation(transcript, answers)
        # A call that broke down on our side and learnt nothing gets the normal retry.
        and not (assistant_failed and not answers)
    )
    callback_queued = False
    parent_id = parent_context.get("id")
    if not parent_id:
        return
    first = {"transcript": transcript} | ({"extracted_data": answered} if answered else {})
    if alert:
        first["summary"] = alert

    async def claim_owned():
        original = await database.get_call_log(call_id)
        if not original or original["parent_id"] != parent_id:
            return None
        return await _claim(call_id, parent_id, first, emergency=emergency)

    try:
        # Ownership and claim share the outage budget, including a lost write receipt.
        log = await database.with_retries(claim_owned, patience=database.OUTAGE_PATIENCE_SECONDS)
        if not log:
            log = await database.with_retries(lambda: database.get_call_log(call_id))
            # Already closed, for example by the ring timeout: keep what was said.
            if log and log["parent_id"] == parent_id and log["status"] in FINAL_STATUSES and transcript.strip():
                await database.update_call_log(call_id, {"transcript": transcript})
                if answered:
                    await process_call_report(parent_context, HealthReport(**answered))
            return

        if answered and not success:  # a successful call saves them with its report
            await process_call_report(
                {**parent_context, "id": parent_id}, HealthReport(**answered)
            )
        if has_recording_refusal(_user_speech(transcript)):
            await _withdraw_recording(parent_id, call_id)

        if voicemail and not alert:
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
            if parent.get("id") != parent_id:
                return
            await _save_completed(log, {**parent_context, **parent}, transcript, answers, responded,
                                  alert, medicine_context)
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
            owner = await database.with_retries(lambda: database.get_call_log(call_id))
            if not owner or owner["parent_id"] != parent_id:
                return
            updates = {"summary": alert or NOT_PROCESSED, "transcript": transcript}
            if success:
                # The call went well and only saving it failed: do not ring the parent again.
                await database.with_retries(
                    lambda: database.execute(
                        database.table("call_logs")
                        .update({**updates, "status": "completed"})
                        .eq("id", call_id)
                        .eq("parent_id", parent_id)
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
        log = await database.with_retries(lambda: database.get_call_log(call_id))
        if not log or (parent_id is not None and log["parent_id"] != parent_id):
            return
        await fail_call_once(
            call_id, {"summary": "The call could not be completed."}, reason=CALL_DROPPED
        )
    except Exception as e:
        logger.error(f"[PostCall] Abort of call {call_id} failed ({type(e).__name__}).")
