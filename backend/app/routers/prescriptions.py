"""A parent's prescriptions and lab reports: sent, read, corrected and confirmed."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from app.dependencies import check_subscription, get_current_user_id
from app.schemas import DocumentKind, PrescriptionConfirm, ReadingLanguage
from app.services import parent_service, prescriptions

router = APIRouter(prefix="/parents/{parent_id}/prescriptions", tags=["prescriptions"])

UserId = Annotated[str, Depends(get_current_user_id)]


async def _own_parent(parent_id: str, user_id: UserId) -> dict:
    return await parent_service.owned_parent(parent_id, user_id)


OwnParent = Annotated[dict, Depends(_own_parent)]


async def _document(request: Request) -> bytes:
    """The body, given up on as soon as it is too large."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > prescriptions.MAX_BYTES:
            raise HTTPException(status_code=413, detail=prescriptions.TOO_LARGE)
    return bytes(body)


@router.post("", status_code=202, dependencies=[Depends(check_subscription)])
async def send_document(
    request: Request,
    parent: OwnParent,
    user_id: UserId,
    kind: DocumentKind,
    later: BackgroundTasks,
    language: ReadingLanguage = "en-IN",
) -> dict:
    document = await _document(request)
    return await prescriptions.submit(user_id, parent["id"], kind, language, document, later)


@router.get("")
async def list_documents(parent: OwnParent) -> list[dict]:
    return await prescriptions.documents(parent["id"])


@router.get("/{prescription_id}")
async def get_document(prescription_id: str, parent: OwnParent) -> dict:
    return await prescriptions.progress(parent["id"], prescription_id)


@router.put("/{prescription_id}/confirm")
async def confirm_document(
    prescription_id: str, payload: PrescriptionConfirm, parent: OwnParent
) -> dict:
    return await prescriptions.confirm(parent, prescription_id, payload)


@router.delete("/{prescription_id}", status_code=204)
async def delete_document(prescription_id: str, parent: OwnParent) -> None:
    await prescriptions.remove(parent["id"], prescription_id)
