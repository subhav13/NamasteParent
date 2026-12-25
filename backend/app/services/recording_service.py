"""Access to call recordings held by Piopiy. Recording URLs are never logged."""

from pathlib import PurePosixPath
from urllib.parse import urlsplit

import httpx

from app.logger import logger
from config import settings

DELETE_ENDPOINT = "https://rest.telecmi.com/v3/recording"


def is_trusted_recording_url(url: str) -> bool:
    """Only Piopiy hosts over HTTPS may receive our API token."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and (host == "piopiy.com" or host.endswith(".piopiy.com"))
        and parts.username is None
        and port in (None, 443)
        and "\\" not in url
    )


def delete_recording(recording_url: str) -> bool:
    """Best-effort deletion. Never raises."""
    if not recording_url or not settings.PIOPIY_API_TOKEN:
        return False
    try:
        recording_id = PurePosixPath(urlsplit(recording_url).path).stem
        if not recording_id:
            return False
        response = httpx.delete(
            f"{DELETE_ENDPOINT}/{recording_id}",
            headers={"Authorization": f"Bearer {settings.PIOPIY_API_TOKEN}"},
            timeout=15,
        )
    except Exception as e:
        logger.error(f"[Recording] Deletion failed ({type(e).__name__}).")
        return False
    if response.status_code not in (200, 204):
        logger.error(f"[Recording] Deletion failed with status {response.status_code}.")
        return False
    return True
