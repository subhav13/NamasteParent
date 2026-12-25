"""Schema-constrained JSON from Sarvam, with Gemini as the fallback."""

import asyncio

import httpx
from pydantic import BaseModel

from app.logger import logger
from config import settings

TIMEOUT_SECONDS = 60
# Payment and permission problems do not fix themselves on a second attempt.
_NO_RETRY_STATUSES = {402, 403}


class LLMUnavailable(RuntimeError):
    """No configured model returned valid output."""


def _strict(node: object) -> object:
    """A schema in which every field must be written.

    Given a field it may leave out, Sarvam often does, and pain or the whole summary goes
    missing from an otherwise valid reply.
    """
    if isinstance(node, list):
        return [_strict(item) for item in node]
    if not isinstance(node, dict):
        return node
    node = {key: _strict(value) for key, value in node.items() if key != "default"}
    if "properties" in node:
        node |= {"required": list(node["properties"]), "additionalProperties": False}
    return node


async def _sarvam(system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
    body = {
        "model": settings.SARVAM_EXTRACTION_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 4096,
        "reasoning_effort": "low",
        "temperature": 0.2,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "strict": True,
                "schema": _strict(schema.model_json_schema()),
            },
        },
    }
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        response = await client.post(
            f"{settings.SARVAM_LLM_BASE_URL.rstrip('/')}/chat/completions",
            headers={"api-subscription-key": settings.SARVAM_API_KEY},
            json=body,
        )
    response.raise_for_status()
    return schema.model_validate_json(response.json()["choices"][0]["message"]["content"] or "")


async def _gemini(system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    response = await asyncio.wait_for(
        client.aio.models.generate_content(
            model=settings.GEMINI_EXTRACTION_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.2,
            ),
        ),
        timeout=TIMEOUT_SECONDS,
    )
    return schema.model_validate_json(response.text or "")


async def generate_json(system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
    if settings.SARVAM_API_KEY:
        for attempt in (1, 2):
            try:
                return await _sarvam(system, prompt, schema)
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                logger.warning(f"[LLM] Sarvam returned {status} (attempt {attempt}).")
                if status in _NO_RETRY_STATUSES:
                    break
            except Exception as e:
                logger.warning(f"[LLM] Sarvam failed ({type(e).__name__}, attempt {attempt}).")
    if settings.GEMINI_API_KEY:
        try:
            return await _gemini(system, prompt, schema)
        except Exception as e:
            logger.warning(f"[LLM] Gemini failed ({type(e).__name__}).")
    raise LLMUnavailable("No model could produce the structured output.")
