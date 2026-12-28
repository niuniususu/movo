"""MOVO business block protocol HTTP API (`/api/movo-ui/blocks`).

Mirrors the Job Hub router conventions in `interaction_pages.py`: the router
has no own prefix, `main.py` includes it with `prefix="/api"`, and every error
uses `HTTPException(detail={"code": ..., "message": ...})`.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.principal import ApiPrincipal, require_api_principal

logger = logging.getLogger(__name__)

router = APIRouter(tags=["movo-ui-blocks"])


def _block_hub():
    from app.movo_ui import blocks as block_hub

    return block_hub


def _http_error(exc: Any) -> HTTPException:
    return HTTPException(
        status_code=int(getattr(exc, "status_code", 400) or 400),
        detail={
            "code": str(getattr(exc, "code", "block_error") or "block_error"),
            "message": str(getattr(exc, "message", "") or getattr(exc, "code", "block error")),
        },
    )


@router.get("/movo-ui/blocks/catalog")
async def get_block_catalog(
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """Whitelisted block types (same specs as the frontend gallery)."""
    del principal
    return {"blocks": _block_hub().block_catalog()}


@router.get("/movo-ui/blocks")
async def list_blocks(
    conversationId: str = Query(default=""),
    messageId: str = Query(default=""),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """All blocks of one conversation, scoped to the caller's tenant/user."""
    block_hub = _block_hub()
    conversation_id = str(conversationId or "").strip()
    if not conversation_id:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_conversation_id", "message": "conversationId is required"},
        )
    try:
        blocks = await block_hub.list_blocks(
            conversation_id,
            principal=principal,
            **({"message_id": messageId.strip()} if messageId.strip() else {}),
        )
    except block_hub.BlockError as exc:
        raise _http_error(exc)
    return {"blocks": blocks}


@router.get("/movo-ui/blocks/{block_id}")
async def get_block(
    block_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    block_hub = _block_hub()
    doc = await block_hub.get_block(block_id)
    if doc is None or not block_hub.block_visible(doc, principal):
        raise HTTPException(status_code=404, detail={"code": "block_not_found", "message": "block not found"})
    return {"block": block_hub.public_block(doc)}


@router.post("/movo-ui/blocks/{block_id}/actions")
async def submit_block_action(
    block_id: str,
    payload: dict[str, Any],
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    """Submit one interaction response; the server records it and returns the updated block."""
    block_hub = _block_hub()
    doc = await block_hub.get_block(block_id)
    if doc is None or not block_hub.block_visible(doc, principal):
        raise HTTPException(status_code=404, detail={"code": "block_not_found", "message": "block not found"})
    try:
        block = await block_hub.submit_action(block_id, payload, principal=principal)
    except block_hub.BlockError as exc:
        raise _http_error(exc)
    return {"block": block}
