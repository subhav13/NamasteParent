"""Authentication and size limit for Piopiy webhooks."""

from fastapi import HTTPException, Request

from app.logger import logger
from app.security.compare import secret_matches
from config import settings

MAX_PIOPIY_WEBHOOK_BYTES = 256 * 1024


def _too_large() -> HTTPException:
    logger.warning("[Piopiy Webhook] Payload exceeds the size limit.")
    return HTTPException(status_code=413, detail="Webhook payload too large")


async def verify_piopiy_webhook(request: Request) -> None:
    """Check the shared secret, then read the body into request.state.piopiy_payload_body."""
    if settings.PIOPIY_WEBHOOK_SECRET:
        if not secret_matches(
            request.headers.get("x-webhook-secret"), settings.PIOPIY_WEBHOOK_SECRET
        ):
            logger.warning("[Piopiy Webhook] Missing or invalid webhook secret.")
            raise HTTPException(status_code=403, detail="Invalid webhook secret")
    elif settings.is_production:
        logger.error("[Piopiy Webhook] PIOPIY_WEBHOOK_SECRET is not configured.")
        raise HTTPException(status_code=403, detail="Webhook authentication is not configured")
    else:
        logger.warning("[Piopiy Webhook] No secret configured; accepted in development only.")

    content_length = request.headers.get("content-length")
    if content_length:
        if not content_length.isdigit():
            raise HTTPException(status_code=400, detail="Invalid Content-Length")
        if int(content_length) > MAX_PIOPIY_WEBHOOK_BYTES:
            raise _too_large()

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_PIOPIY_WEBHOOK_BYTES:
            raise _too_large()
    request.state.piopiy_payload_body = bytes(body)
