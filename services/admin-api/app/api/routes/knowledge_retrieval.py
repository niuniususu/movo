"""Admin smoke-test endpoint for the tenant knowledge retrieval chain."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_current_admin_user
from app.services.knowledge_retrieval_test import (
    RetrievalTestError,
    RetrievalTestPayload,
    run_retrieval_test,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/test")
async def test_knowledge_retrieval(
    payload: RetrievalTestPayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = str(current_user.get("main_id") or "default")
    try:
        return await run_retrieval_test(main_id=main_id, payload=payload)
    except RetrievalTestError as exc:
        logger.warning("knowledge retrieval test failed: code=%s main_id=%s", exc.code, main_id)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
