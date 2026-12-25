"""Fallback pipeline: Gemini Live handles speech and reasoning in one model."""

from piopiy.frames.frames import LLMRunFrame
from piopiy.processors.aggregators.llm_context import LLMContext
from piopiy.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from piopiy.services.google.gemini_live.llm import (
    GeminiLiveLLMService,
    GeminiModalities,
    GeminiVADParams,
    InputParams,
)
from piopiy.transcriptions.language import Language
from piopiy.transports.base_transport import BaseTransport

from app import languages
from app.voice.pipeline import VoicePipeline, build_task, capture_assistant_turns
from app.voice.prompts import build_greeting, build_system_prompt
from app.voice.session import BotSpeechTap, CallSession, SpokenTextTracker, UserTranscriptTap
from app.voice.tools import TOOLS, register_tools
from config import settings


# The languages the voice SDK lists for Gemini Live. It does not list Punjabi or Odia, and a code
# the service refuses would end the call: those keep hi-IN, and the prompt names the language.
SPEECH_LANGUAGES = {
    "hi-IN": Language.HI_IN,
    "bn-IN": Language.BN_IN,
    "ta-IN": Language.TA_IN,
    "te-IN": Language.TE_IN,
    "mr-IN": Language.MR_IN,
    "gu-IN": Language.GU_IN,
    "kn-IN": Language.KN_IN,
    "ml-IN": Language.ML_IN,
}


class GeminiLiveService(SpokenTextTracker, GeminiLiveLLMService):
    # Gemini Live only receives a tool result when the context is pushed back to it.
    needs_tool_results = True

    def __init__(self, *, session: CallSession, **kwargs):
        self.session = session
        super().__init__(**kwargs)


def build_gemini_pipeline(session: CallSession, transport: BaseTransport) -> VoicePipeline:
    language = languages.call_language(session.parent_context.get("language"))
    llm = GeminiLiveService(
        session=session,
        api_key=settings.GEMINI_API_KEY,
        model=settings.GEMINI_VOICE_MODEL,
        voice_id=settings.GEMINI_VOICE_ID,
        system_instruction=build_system_prompt(session.parent_context),
        tools=TOOLS,
        params=InputParams(
            modalities=GeminiModalities.AUDIO,
            language=SPEECH_LANGUAGES.get(language, Language.HI_IN),
            vad=GeminiVADParams(silence_duration_ms=700),
        ),
    )
    register_tools(llm, session)
    context = LLMContext()
    aggregators = LLMContextAggregatorPair(context)
    capture_assistant_turns(aggregators.assistant(), session)

    task = build_task(
        [
            transport.input(),
            aggregators.user(),
            UserTranscriptTap(session),  # Gemini sends user transcripts upstream
            llm,
            transport.output(),
            BotSpeechTap(session),
            aggregators.assistant(),
        ]
    )

    async def greet() -> None:
        greeting = build_greeting(session.parent_context)
        context.add_message(
            {"role": "user", "content": f"(The call has connected. Greet now by saying: {greeting})"}
        )
        await task.queue_frame(LLMRunFrame())

    return VoicePipeline(task=task, greet=greet)
