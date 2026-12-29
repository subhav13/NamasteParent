"""The Sarvam voice pipeline: all three models on one phone call.

phone audio -> Silero VAD -> Saaras (STT) -> Sarvam 105B (LLM) -> spoken guard -> Bulbul (TTS)
-> phone audio
"""

from piopiy.adapters.schemas.tools_schema import ToolsSchema
from piopiy.audio.vad.silero import SileroVADAnalyzer
from piopiy.audio.vad.vad_analyzer import VADParams
from piopiy.frames.frames import TTSSpeakFrame
from piopiy.processors.aggregators.llm_context import LLMContext
from piopiy.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from piopiy.transports.base_transport import BaseTransport
from piopiy.transports.services.telecmi import TelecmiParams
from piopiy.turns.user_start.min_words_user_turn_start_strategy import (
    MinWordsUserTurnStartStrategy,
)
from piopiy.turns.user_stop.transcription_user_turn_stop_strategy import (
    TranscriptionUserTurnStopStrategy,
)
from piopiy.turns.user_turn_strategies import UserTurnStrategies

from app import languages
from app.services import speech
from app.voice.pipeline import (
    SAMPLE_RATE_IN,
    SAMPLE_RATE_OUT,
    VoicePipeline,
    build_task,
    capture_assistant_turns,
)
from app.voice.prompts import build_greeting, build_system_prompt
from app.voice.sarvam_services import (
    BulbulTTSService,
    SaarasRealtimeSTTService,
    SarvamLLMService,
)
from app.voice.session import BotSpeechTap, CallSession, UserTranscriptTap
from app.voice.second_opinion import second_opinion
from app.voice.spoken_guard import SpokenGuard
from app.voice.tools import TOOLS, register_tools
from config import settings

VAD_STOP_SECONDS = 0.7
# The SDK's default of 0.6 misses much of a soft voice on a phone line.
VAD_MIN_VOLUME = 0.12


def speech_settings(parent: dict) -> tuple[str, str, str]:
    """What Saaras listens for, what Bulbul speaks, and in which voice."""
    own = parent.get("language")
    language = languages.call_language(own)
    if own in languages.CALL_LANGUAGES:
        listen = say = own
    else:
        # SARVAM_LANGUAGE as it stands: it may be "auto" for listening, or en-IN.
        listen = settings.SARVAM_LANGUAGE
        say = listen if listen in languages.READING_LANGUAGES else language
    return listen, say, speech.voice_for(language)


def build_sarvam_pipeline(
    session: CallSession, transport: BaseTransport, *, owner_test: bool = False
) -> VoicePipeline:
    listen, say, voice = speech_settings(session.parent_context)
    # Speech to text: Saaras, with turn boundaries sent by the local VAD.
    stt = SaarasRealtimeSTTService(
        api_key=settings.SARVAM_API_KEY,
        model=settings.SARVAM_STT_MODEL,  # saaras:v4
        language_code=listen,
        mode=settings.SARVAM_STT_MODE,
    )
    # Conversation and tool calls: Sarvam 105B.
    llm = SarvamLLMService(
        api_key=settings.SARVAM_API_KEY,
        model=settings.SARVAM_LLM_MODEL,
        base_url=settings.SARVAM_LLM_BASE_URL,  # POST /v2/chat/completions
        session=session,
    )
    # Speech: Bulbul.
    tts = BulbulTTSService(
        api_key=settings.SARVAM_API_KEY,
        model=settings.SARVAM_TTS_MODEL,  # bulbul:v4-flash
        voice=voice,
        language_code=say,
    )

    register_tools(llm, session, end_only=owner_test)
    if owner_test:
        tools = ToolsSchema(standard_tools=[t for t in TOOLS.standard_tools if t.name == "end_call"])
        prompt = (
            "You are Asha, an AI on a short audio test in Hindi. You just asked whether the "
            "owner can hear you. Acknowledge briefly, say goodbye and use end_call. "
            "Never collect personal information, promise callbacks or give medical advice. "
            "Refer medical questions to a doctor. For emergencies urge calling 112 now or "
            "getting a nearby family member. Never request passwords, OTPs or financial details."
        )
    else:
        tools = TOOLS
        prompt = build_system_prompt(session.parent_context)
    context = LLMContext([{"role": "system", "content": prompt}], tools=tools)
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=UserTurnStrategies(
                # Only recognised words may interrupt: a cough or a door must not silence the
                # assistant. Final transcripts only, because an interruption triggered by a
                # partial one throws away the final transcript queued behind it.
                # Accept early replies without tearing down the owner's one TTS socket.
                start=[
                    MinWordsUserTurnStartStrategy(
                        min_words=1, use_interim=False, enable_interruptions=not owner_test
                    )
                ],
                stop=[TranscriptionUserTurnStopStrategy(timeout=0.2)],
            )
        ),
    )
    capture_assistant_turns(aggregators.assistant(), session)

    task = build_task(
        [
            transport.input(),
            stt,
            UserTranscriptTap(session),
            aggregators.user(),
            llm,
            # what it passes on is what is said, stored and remembered
            SpokenGuard(session, second_opinion()),
            tts,
            transport.output(),
            BotSpeechTap(session),
            aggregators.assistant(),
        ]
    )

    async def greet() -> None:
        # The greeting is fixed text, so record it here instead of asking the model.
        greeting = (
            "नमस्ते, मैं आशा, एक एआई सहायक हूँ। यह एक टेस्ट कॉल है। क्या आपको मेरी आवाज़ सुनाई दे रही है?"
            if owner_test else build_greeting(session.parent_context)
        )
        context.add_message({"role": "assistant", "content": greeting})
        session.add_line("Assistant", greeting)
        session.last_assistant_text = greeting
        await task.queue_frame(TTSSpeakFrame(greeting))

    return VoicePipeline(task=task, greet=greet)


def transport_params(provider: str = "sarvam") -> TelecmiParams:
    """Phone audio settings. Silero VAD marks where speech starts and stops."""
    vad = VADParams(stop_secs=VAD_STOP_SECONDS)
    # Gemini Live detects turns on its own servers. There the local detector only cuts playback,
    # so making it more sensitive would just let more noise do that.
    if provider == "sarvam":
        vad.min_volume = VAD_MIN_VOLUME
    return TelecmiParams(
        audio_in_enabled=True,
        audio_out_enabled=True,
        audio_in_sample_rate=SAMPLE_RATE_IN,
        audio_out_sample_rate=SAMPLE_RATE_OUT,
        vad_analyzer=SileroVADAnalyzer(params=vad),
    )
