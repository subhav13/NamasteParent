"""Say something in another language. Nothing typed here is stored."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_current_user_id
from app.schemas import TranslateRequest, Translation
from app.services import translation

router = APIRouter(tags=["translate"])


@router.post("/translate")
async def translate(
    payload: TranslateRequest, user_id: Annotated[str, Depends(get_current_user_id)]
) -> Translation:
    [text] = await translation.on_request(
        user_id, [payload.text], payload.source_language, payload.target_language
    )
    return Translation(translated_text=text)
