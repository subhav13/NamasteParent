"""The first thing to say, heard and written in Latin letters. Nothing sent here is stored."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.dependencies import get_current_user_id
from app.schemas import LatinLetters, SpeechRequest, TransliterateRequest
from app.services import sarvam_transliterate, speech, translation

router = APIRouter(tags=["speech"])

UserId = Annotated[str, Depends(get_current_user_id)]


@router.post("/speech")
async def say(payload: SpeechRequest, user_id: UserId) -> Response:
    if not speech.is_set_up():
        raise HTTPException(status_code=503, detail=speech.NOT_SET_UP)
    await translation.charge(user_id, len(payload.text))
    try:
        audio = await speech.speak(payload.text, payload.language, speech.voice_for(payload.language))
    except speech.SpeechFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return Response(
        speech.wav(audio), media_type="audio/wav", headers={"Cache-Control": "private, no-store"}
    )


@router.post("/transliterate")
async def latin_letters(payload: TransliterateRequest, user_id: UserId) -> LatinLetters:
    if not sarvam_transliterate.is_set_up():
        raise HTTPException(status_code=503, detail=sarvam_transliterate.NOT_SET_UP)
    await translation.charge(user_id, len(payload.text))
    try:
        written = await sarvam_transliterate.transliterate(payload.text, payload.language)
    except sarvam_transliterate.TransliterationFailed as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return LatinLetters(text=written)
