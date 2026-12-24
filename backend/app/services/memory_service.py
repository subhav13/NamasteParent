"""A short rolling note about the parent, carried into the next call."""

from pydantic import BaseModel

from app import database
from app.logger import logger
from app.services.llm_json import generate_json

MAX_MEMORY_CHARS = 500

SYSTEM_PROMPT = """You maintain a short note that helps a caller follow up on an elderly
parent. Merge the previous note with today's summary into at most two sentences of natural
Hinglish. Keep only temporary things: pain, fever, weakness, mood, plans. Leave out long-term
conditions and regular medicines. Do not use relative time words such as today, aaj,
yesterday or kal. Drop anything that is no longer relevant."""


class MemoryNote(BaseModel):
    context: str


async def condense_memory(parent: dict, summary: str) -> None:
    """Store the new note and count the call."""
    try:
        try:
            memory = await database.get_parent_memory(parent["id"])
        except ValueError:
            memory = {}
        previous = memory.get("rolling_short_term_context") or ""
        try:
            prompt = (
                f"Parent: {parent['name']} ({parent.get('gender') or 'gender unknown'})\n"
                f"Previous note: {previous or 'none'}\nToday's summary: {summary}"
            )
            note = (await generate_json(SYSTEM_PROMPT, prompt, MemoryNote)).context
        except Exception as e:
            logger.warning(f"[Memory] Condensing failed ({type(e).__name__}); truncating.")
            note = f"{summary} {previous}"
        await database.execute(
            database.rpc(
                "increment_parent_call_count",
                {"p_parent_id": parent["id"], "p_new_context": note.strip()[:MAX_MEMORY_CHARS]},
            )
        )
    except Exception as e:
        logger.error(f"[Memory] Could not update memory ({type(e).__name__}).")
