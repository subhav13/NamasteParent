"""Call endpoints: the family's manual trigger, task workers and the provider webhook."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request

from app.dependencies import check_subscription, get_current_user_id, verify_cloud_tasks_token
from app.schemas import (
    BusyCallbackRequest,
    RetryCallRequest,
    TimeoutMonitorRequest,
    TriggerCallRequest,
)
from app.security.provider_webhooks import verify_piopiy_webhook
from app.services import call_workers
from app.services.provider_status import handle_status_callback

router = APIRouter(prefix="/calls", tags=["calls"])

Worker = [Depends(verify_cloud_tasks_token)]


@router.post("/trigger/{parent_id}", dependencies=[Depends(check_subscription)])
async def trigger_call(
    parent_id: str,
    user_id: Annotated[str, Depends(get_current_user_id)],
    _: Annotated[TriggerCallRequest, Body(default_factory=TriggerCallRequest)],
) -> dict:
    return await call_workers.trigger_call(parent_id, user_id)


@router.post("/execute-retry", dependencies=Worker)
async def execute_retry(payload: RetryCallRequest) -> dict:
    return await call_workers.execute_retry(payload)


@router.post("/execute-busy-callback", dependencies=Worker)
async def execute_busy_callback(payload: BusyCallbackRequest) -> dict:
    return await call_workers.execute_busy_callback(payload)


@router.post("/monitor-timeout", dependencies=Worker)
async def monitor_timeout(payload: TimeoutMonitorRequest) -> dict:
    return await call_workers.monitor_timeout(payload)


@router.post("/status-callback", dependencies=[Depends(verify_piopiy_webhook)])
async def status_callback(request: Request) -> dict:
    return await handle_status_callback(request.state.piopiy_payload_body)
