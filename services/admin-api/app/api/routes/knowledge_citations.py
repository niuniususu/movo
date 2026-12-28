"""Admin audit of knowledge citations in recent conversation answers."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_current_admin_user
from app.services.knowledge_citation_audit import (
    MAX_ANSWERS,
    CitationAuditError,
    build_citation_audit,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/audit")
async def get_knowledge_citation_audit(
    limit: int = Query(default=20, ge=1, le=MAX_ANSWERS),
    sessionId: str = Query(default="", max_length=64),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    try:
        return await build_citation_audit(main_id=main_id, limit=limit, session_id=sessionId)
    except CitationAuditError as exc:
        logger.warning("knowledge citation audit failed: code=%s main_id=%s", exc.code, main_id)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
