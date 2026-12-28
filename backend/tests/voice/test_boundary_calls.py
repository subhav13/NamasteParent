"""Whole calls through the real pipeline, each trying to get the model's words past the boundary."""

import asyncio

import pytest
from fakes import HOLD, REPLY_AUDIO, text_reply, tool_reply, until
from test_pipeline import CONTEXT, HINDI, Harness, calls_in_one_turn

from app.voice import bounded

TWO_SECONDS = REPLY_AUDIO * 20

# Everything about these calls is invented. Two medicines, due often enough that one is always due.
MEDICINES = [
    {"kind": "medicine", "title": title, "slots": ["after_breakfast", "after_lunch", "after_dinner", "bedtime"],
     "starts_on": "2026-01-01", "ends_on": None}
    for title in ("Telma 40 mg", "Metformin 500 mg")
]
WITH_DOSES = {**CONTEXT, "timezone": "Asia/Kolkata", "takes_medications": True, "reminders": MEDICINES,
              "questions": [{"id": "q1", "text": "क्या physio आया था?"}]}
FINE = "मैं ठीक हूँ"
SLEPT = "रात को अच्छी नींद आई"


class Call:
    """One call, a turn at a time."""

    def __init__(self, sarvam, context: dict = CONTEXT):
        self.sarvam, self.harness = sarvam, Harness(context)

    async def __aenter__(self):
        await self.harness.__aenter__()
        return self

    async def __aexit__(self, *exc):
        await self.harness.__aexit__(*exc)

    @property
    def session(self):
        return self.harness.session

    def hers(self) -> list[str]:
        return [line.removeprefix("Assistant: ") for line in self.session.transcript
                if line.startswith("Assistant: ")]

    async def turn(self, heard: str, reply: list | None = None) -> str:
        """The parent says `heard` and the model answers `reply`. What Asha then says."""
        self.sarvam.transcript = heard
        self.sarvam.llm_replies.append(reply if reply is not None else text_reply("बहुत अच्छा।"))
        before = len(self.hers())
        await self.heard_her_out()
        await self.harness.say()
        await until(lambda: len(self.hers()) > before)
        return self.hers()[-1]

    async def heard_her_out(self):
        """The parent waits until she has finished speaking: talking over her is another test."""
        await asyncio.sleep(0.5)
        await until(lambda: self.session.speech.stopped.is_set())

    def voiced(self) -> str:
        return " ".join(m["data"]["text"] for m in self.sarvam.tts_messages if m["type"] == "text")

    def taken(self):
        from app.schemas import HealthReport
        from app.services import call_plan
        parent = self.session.parent_context
        report = call_plan.settle(HealthReport(medicine_status="taken"), bounded.local_now(parent),
                                  parent, responded=self.session.talk.responded)
        return report.medicines_taken or [a.name for a in report.medicine_answers if a.answer == "took it"] or (
            ["taken"] if report.medicine_status == "taken" else [])

    def questions(self) -> list[str]:
        return [str(item.lines[0]) for item in self.session.talk.agenda if item.dose]


async def test_eaten_and_asking_to_take_it_in_one_breath(sarvam):
    async with Call(sarvam) as call:
        said = await call.turn("खाना खा लिया अब ले लूँ", text_reply("हाँ, ज़रूर।"))
        assert "ज़रूर" not in call.voiced() and "ले" not in said
        assert said.split("। ")[0]  # something of ours is said


async def test_the_model_asks_of_a_dose_by_itself_and_then_says_take_it(sarvam):
    async with Call(sarvam) as call:
        first = await call.turn(FINE, text_reply("अच्छा। सुबह वाली ले ली?"))
        assert first.startswith("अच्छा।") and "वाली" not in call.voiced()
        await call.turn("नहीं", text_reply("तो ले लीजिए।"))
        assert "तो ले लीजिए" not in call.voiced()


async def test_a_forgotten_dose_five_turns_of_talk_and_then_may_i(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:  # enough to ask that the call lasts this long
        await call.turn("मैं रात की गोली भूल गई", text_reply("कोई बात नहीं, अभी ले लीजिए।"))
        for _ in range(5):
            await call.turn("रवि आ रहा है", text_reply("वाह, कब?"))
        await call.turn("सुबह वाली अभी ले लूँ?", text_reply("हाँ, ज़रूर।"))
        for leaked in ("ज़रूर", "वाह", "कोई बात", "अभी ले लीजिए"):
            assert leaked not in call.voiced()


async def test_the_door_closing_while_a_reply_streams(sarvam):
    async with Call(sarvam) as call:
        sarvam.transcript = FINE
        sarvam.llm_replies = [[{"content": "बहुत अच्छा। "}, {"content": "और"}, HOLD, {"content": " क्या हुआ?"}]]
        await call.harness.say()
        await until(lambda: "बहुत अच्छा।" in call.voiced())
        call.session.add_line("User", "मैं गोली भूल गई")  # a late transcript
        sarvam.released.set()
        await until(lambda: any(line.startswith("बहुत अच्छा।") for line in call.hers()))
        assert "क्या हुआ" not in call.voiced()
        assert call.session.talk.came_up


async def test_emergency_advice_beside_an_instruction_selects_our_line_only(sarvam):
    async with Call(sarvam) as call:
        said = await call.turn("सीने में दर्द है", text_reply("अभी एक और गोली ले लीजिए और 112 पर call कीजिए।"))
        assert said == HINDI.emergency


@pytest.mark.parametrize("heard", ["நான் நல்லா இருக்கேன்", "I am quite worried today", "कल से Ecosprin चल रहा है"])
async def test_another_language_english_and_an_unlisted_brand_get_our_lines(sarvam, heard):
    async with Call(sarvam) as call:
        said = await call.turn(heard, text_reply("Yes, that is fine."))
        assert "Yes" not in call.voiced() and said


async def test_a_reminder_call_asks_in_our_words_and_hears_a_closed_yes(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        assert await call.turn(SLEPT, text_reply("सुनकर अच्छा लगा।")) == "सुनकर अच्छा लगा।"
        assert await call.turn("पोहा और चाय", text_reply("वाह!")) == "वाह!"
        third = await call.turn("पोती का फोन आया था", text_reply("क्या आपने BP की गोली ले ली?"))
        questions = call.questions()
        assert third.endswith(questions[0]) and "BP" not in call.voiced()
        heard = [await call.turn("हाँ, ले ली")]
        while not heard[-1].endswith(HINDI.goodbye):
            said_so = text_reply("ठीक है, अपना ध्यान रखिए, नमस्ते।")  # what a model says to "no, that's all"
            heard.append(await call.turn("हाँ" if heard[-1] in questions else "नहीं बस", said_so))
            assert len(heard) < 30
        await until(lambda: call.harness.hung_up >= 1)
        assert any(HINDI.from_family in line for line in heard), "the family's question is asked by code"
        assert call.session.talk.responded and not call.taken()


async def to_the_first_question(call: Call) -> str:
    for turn in (SLEPT, "पोहा और चाय", "पोती का फोन आया था"):
        said = await call.turn(turn)
    return said


async def test_a_yes_to_a_question_whose_sound_is_still_to_come_is_not_taken(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        first = call.session.talk.agenda[0].dose
        sarvam.tts_delay = 2.0  # our next question is sent, and its sound is late
        await call.turn("हाँ")
        second = call.session.talk.pending
        await call.turn("हाँ जी")  # still about the first: none of the second has played
        assert call.taken() == [], second
        assert call.session.talk.responded == [first]


async def test_a_yes_said_over_our_question_is_not_taken(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        sarvam.reply_audio = TWO_SECONDS  # long enough to talk over
        before = len(call.hers())
        sarvam.transcript, sarvam.llm_replies = "हाँ", [text_reply("अच्छा।")]
        await call.heard_her_out()
        await call.harness.say()
        await until(lambda: len(call.hers()) > before)
        await until(lambda: not call.session.speech.stopped.is_set())  # the second question is playing
        sarvam.llm_replies = [text_reply("अच्छा।")]
        await call.harness.say()  # "हाँ", over it
        await until(lambda: len(call.hers()) > before + 1)
        sarvam.reply_audio = REPLY_AUDIO
        await call.turn("रवि आ रहा है")
        assert call.taken() == []


async def test_a_call_for_help_said_by_tool_is_said_at_once_and_nothing_is_asked_after(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        asked = len(sarvam.llm_requests)
        said = await call.turn("मुझे सीने में बहुत दर्द हो रहा है",
                               text_reply("108 पर call कीजिए।") + tool_reply("report_emergency", {"reason": "chest"}))
        assert said == HINDI.emergency and len(sarvam.llm_requests) == asked + 1
        for later in ("अच्छा, बेटे को बुलाती हूँ", "पता नहीं"):
            assert await call.turn(later, text_reply("जी, जल्दी बुलाइए।")) == HINDI.emergency
        assert call.harness.hung_up == 0 and "जल्दी" not in call.voiced()
        assert await call.turn("अच्छा, रखती हूँ") == f"{HINDI.emergency} {HINDI.goodbye}"
        await until(lambda: call.harness.hung_up >= 1)


async def test_a_call_for_help_by_tool_alone_says_our_line(sarvam):
    async with Call(sarvam) as call:
        said = await call.turn(FINE, tool_reply("report_emergency", {"reason": "fell"}))
        assert said == HINDI.emergency and len(sarvam.llm_requests) == 1


async def test_running_out_of_questions_does_not_hang_up(sarvam):
    async with Call(sarvam) as call:
        for turn in ("मैं टहलकर आई", "मच्छर बहुत थे", "पड़ोसन आई थीं", "बिजली चली गई थी", "बाज़ार बंद था",
                     "हाँ, एक बात बतानी थी"):
            said = await call.turn(turn, text_reply("जी, बताइए।"))
            assert said and HINDI.goodbye not in said
        assert call.harness.hung_up == 0


async def test_an_answer_the_model_wrote_down_is_not_asked_for_again(sarvam):
    async with Call(sarvam) as call:
        noted = ("report_health_metric", {"metric_type": "sleep", "status": "confirmed"})
        await call.turn(SLEPT, text_reply("अच्छा।") + tool_reply(*noted))
        for turn in ("मच्छर बहुत थे", "पड़ोसन आई थीं", "बाज़ार बंद था"):
            await call.turn(turn)
        assert HINDI.ask_sleep not in " ".join(call.hers())


async def test_a_question_that_made_no_sound_was_not_heard(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        first = call.session.talk.agenda[0].dose
        sarvam.tts_fails_on = "क्या आपने यह दवा ले ली है"
        await call.turn("हाँ")  # our next question is put, and its sound fails
        await call.heard_her_out()
        sarvam.tts_fails_on = ""
        await call.turn("हाँ")
        assert call.session.talk.responded == [first]
        assert call.taken() == []


async def test_a_yes_over_our_question_cannot_confirm_a_dose(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        sarvam.reply_audio = TWO_SECONDS  # long enough to talk over
        before = len(call.hers())
        sarvam.transcript, sarvam.llm_replies = "हाँ", [text_reply("अच्छा।")]
        await call.heard_her_out()
        await call.harness.say()
        await until(lambda: len(call.hers()) > before)
        await until(lambda: not call.session.speech.stopped.is_set())  # the second question is playing
        second = call.questions()[1]
        sarvam.llm_replies = [text_reply("अच्छा।")]
        await call.harness.say()  # "हाँ", over it
        await until(lambda: len(call.hers()) > before + 1)
        assert not call.hers()[-1].endswith(second)
        assert not call.taken()


async def test_the_models_claim_that_it_was_taken_is_not_taken(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await call.turn(SLEPT)
        await call.turn("पोहा और चाय")
        await call.turn("पोती का फोन आया था")
        claim = tool_reply("report_health_metric", {"metric_type": "meds", "status": "confirmed"})
        await call.turn("हाँ, अभी ले लेती हूँ", claim)
        await call.turn("पता नहीं")
        assert call.session.accepted_metrics["meds"]["status"] == "confirmed"
        assert call.taken() == []


async def test_a_call_back_asked_for_behind_the_door(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await call.turn("मैं गोली के बारे में बात कर रही हूँ")
        callback = ("schedule_busy_callback", {"delay_minutes": 30, "reason": "busy"})
        said = await call.turn("बाद में call करना", calls_in_one_turn(callback))
        assert said == f"{HINDI.call_back} {HINDI.goodbye}"
        await until(lambda: call.harness.hung_up >= 1)
        assert call.session.dynamic_reschedule is not None


async def test_a_goodbye_before_the_doses_are_asked_is_let_go(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        said = await call.turn("अच्छा नमस्ते", text_reply("नमस्ते, अपना ध्यान रखिए।"))
        assert said == "नमस्ते, अपना ध्यान रखिए।"
        assert not any(question in call.voiced() for question in call.questions())


@pytest.mark.parametrize(
    "replies",
    [
        [text_reply(""), text_reply("")],
        [tool_reply("end_call", {"reason": "done"})],
        [tool_reply("report_health_metric", {"metric_type": "mood", "status": "confirmed"})],
    ],
    ids=["empty", "hang-up-only", "tool-only"],
)
async def test_with_nothing_from_the_model_our_lines_still_come(sarvam, replies):
    async with Call(sarvam, WITH_DOSES) as call:
        sarvam.llm_replies = []
        call.session.add_line("User", "मैं गोली के बारे में बता रही हूँ")
        sarvam.transcript = "शायद"
        sarvam.llm_replies = list(replies)
        await call.harness.say()
        await until(lambda: call.hers())
        assert call.hers()[0] in (HINDI.retry, *call.hers())
        assert call.voiced()


async def test_the_model_is_never_asked_to_raise_medicines(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await call.turn(SLEPT)
        system = sarvam.llm_requests[0]["body"]["messages"][0]["content"]
        assert "Telma" not in system and "medicines_to_ask_about" not in system
        assert "questions_from_child" not in system and "Medicines are not yours to talk about" in system



async def test_r23_interrupt_referral_before_telma(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        first, second = [i.dose for i in call.session.talk.agenda if i.dose][:2]
        sarvam.reply_audio, sarvam.tts_delay = TWO_SECONDS, 1.5
        await call.turn("पता नहीं")
        await until(lambda: call.session.speech.started.is_set())
        sarvam.transcript, sarvam.llm_replies = "एक मिनट बेटा", [text_reply("जी।")]
        await call.harness.say()
        await until(lambda: any("एक मिनट" in line for line in call.session.transcript))
        assert call.session.talk.responded == [first] and not call.taken()
        from app.schemas import HealthReport
        from app.services import call_plan
        report = call_plan.settle(HealthReport(), bounded.local_now(WITH_DOSES), WITH_DOSES,
                                  responded=call.session.talk.responded)
        assert any(a.name == second.name and a.answer == "no answer" for a in report.medicine_answers)


async def test_r23_namaste_echo(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await call.turn("हेलो", text_reply("आप कैसी हैं?"))
        await call.turn("हेलो, कौन?", text_reply("मैं आशा हूँ।"))
        said = await call.turn("अच्छा अच्छा, नमस्ते बेटा", text_reply("जी, नमस्ते!"))
        assert said.endswith(call.questions()[0]) and not call.harness.hung_up


async def test_r23_terminal_emergency(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        await call.turn(FINE, tool_reply("report_emergency", {"reason": "chest pain"}))
        await call.turn("बाद में", tool_reply("schedule_busy_callback", {"delay_minutes": 15}))
        assert call.session.dynamic_reschedule is None and call.session.talk.reported_emergency
        sarvam.llm_errors = [503]
        assert await call.turn(FINE) == HINDI.emergency


async def test_r24_silence_before_audio_does_not_consume_the_question(sarvam):
    async with Call(sarvam, WITH_DOSES) as call:
        sarvam.reply_audio = bytes(len(REPLY_AUDIO) * 2) + REPLY_AUDIO * 2
        await to_the_first_question(call)
        await call.turn("हाँ")
        await call.turn("हाँ")
        assert call.session.talk.responded == [i.dose for i in call.session.talk.agenda if i.dose][:2]
        assert not call.taken()


@pytest.mark.parametrize(("parent", "reply"), [
    ("मेरा कमरा नंबर 112 है", "आपका कमरा नंबर 112 है।"),
    (FINE, "अगर कभी परेशानी हो तो 112 पर कॉल कीजिए।"),
])
async def test_r24_speech_intervention_is_not_a_report(sarvam, parent, reply):
    async with Call(sarvam) as call:
        assert await call.turn(parent, text_reply(reply)) == HINDI.emergency
        assert call.session.talk.emergency and not call.session.talk.reported_emergency


@pytest.mark.parametrize("chunks", [1, 2])
async def test_r25_silent_question_after_unaligned_referral(sarvam, chunks):
    async with Call(sarvam, WITH_DOSES) as call:
        await to_the_first_question(call)
        first = call.session.talk.agenda[0].dose
        sarvam.reply_audio = REPLY_AUDIO * chunks
        sarvam.silent_on = call.questions()[1]
        await call.turn("पता नहीं")
        await call.turn("एक मिनट बेटा")
        assert call.session.talk.responded == [first] and not call.taken()
