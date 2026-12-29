"""Delayed calls into the worker functions, in process or through Google Cloud Tasks."""

import asyncio
import json
import time
import uuid
from typing import Any

from app.dependencies import oidc_audience
from app.logger import logger
from app.services import local_scheduler
from app.services.communications_guard import (
    CommunicationsStoppedError,
    ensure_communications_allowed,
)
from config import settings


def _create_cloud_task(path: str, payload: dict, delay_seconds: int, name: str | None) -> None:
    from google.api_core.exceptions import AlreadyExists
    from google.cloud import tasks_v2
    from google.protobuf import timestamp_pb2

    client = tasks_v2.CloudTasksClient()
    queue = client.queue_path(
        settings.GCP_PROJECT_ID, settings.GCP_REGION, settings.GCP_QUEUE_NAME
    )
    schedule_time = timestamp_pb2.Timestamp()
    schedule_time.FromSeconds(int(time.time() + delay_seconds))
    task: dict[str, Any] = {
        "http_request": {
            "http_method": tasks_v2.HttpMethod.POST,
            "url": f"{settings.APP_URL.rstrip('/')}{path}",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload).encode(),
            "oidc_token": {
                "service_account_email": settings.SERVICE_ACCOUNT_EMAIL,
                "audience": oidc_audience(),
            },
        },
        "schedule_time": schedule_time,
    }
    if name:
        task["name"] = f"{queue}/tasks/{name}"
    try:
        client.create_task(request={"parent": queue, "task": task})
    except AlreadyExists:
        logger.info(f"[TaskQueue] Task {name} is already queued.")


async def enqueue(
    path: str, payload: dict, delay_seconds: int, dedup_name: str | None = None
) -> bool:
    """Schedule a POST of `payload` to `path`. Returns False if nothing was scheduled."""
    if settings.OWNER_CALL_ONLY:
        return False
    try:
        await ensure_communications_allowed()
    except CommunicationsStoppedError:
        logger.warning(f"[TaskQueue] Dropped {path}: communications stopped.")
        return False

    try:
        if settings.SCHEDULER_BACKEND == "local":
            key = dedup_name or str(uuid.uuid4())
            return local_scheduler.schedule(path, payload, delay_seconds, key)

        if not (settings.GCP_PROJECT_ID and settings.APP_URL and settings.SERVICE_ACCOUNT_EMAIL):
            logger.error(f"[TaskQueue] Cloud Tasks is not configured; cannot schedule {path}.")
            return False
        await asyncio.to_thread(_create_cloud_task, path, payload, delay_seconds, dedup_name)
        return True
    except Exception as e:
        logger.error(f"[TaskQueue] Failed to schedule {path} ({type(e).__name__}).")
        return False
