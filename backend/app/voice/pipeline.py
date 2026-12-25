"""Plumbing shared by the two speech providers."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from piopiy.pipeline.pipeline import Pipeline
from piopiy.pipeline.runner import PipelineRunner
from piopiy.pipeline.task import PipelineParams, PipelineTask
from piopiy.processors.frame_processor import FrameProcessor

from app.voice.session import CallSession

SAMPLE_RATE_IN = 16000
SAMPLE_RATE_OUT = 24000
IDLE_TIMEOUT_SECONDS = 60


@dataclass
class VoicePipeline:
    task: PipelineTask
    greet: Callable[[], Awaitable[None]]

    async def run(self) -> None:
        await PipelineRunner(handle_sigint=False).run(self.task)

    async def stop(self) -> None:
        await self.task.cancel()


def build_task(processors: list[FrameProcessor]) -> PipelineTask:
    return PipelineTask(
        Pipeline(processors),
        params=PipelineParams(
            allow_interruptions=True,
            audio_in_sample_rate=SAMPLE_RATE_IN,
            audio_out_sample_rate=SAMPLE_RATE_OUT,
        ),
        idle_timeout_secs=IDLE_TIMEOUT_SECONDS,
    )


def capture_assistant_turns(aggregator: FrameProcessor, session: CallSession) -> None:
    @aggregator.event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn_stopped(_aggregator, message):
        session.add_line("Assistant", message.content)
