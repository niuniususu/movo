"""REST API for the ``movo_runs`` ledger (T-0098 §3).

Read-only: runs are created and advanced server-side from ``movo.ui``
directives and interaction/job transitions.  Scope is enforced through
``require_api_principal`` (``main_id`` always, plus ``user_id`` for end-user
principals); a run outside the caller's scope is indistinguishable from a
missing one (404, or omitted from the list).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.principal import ApiPrincipal, require_api_principal
from app.movo_ui import runs

logger = logging.getLogger(__name__)

router = APIRouter(tags=["runs"])


def _scope_user(principal: ApiPrincipal) -> str | None:
    """End-user callers only see their own runs; service principals see main scope."""
    return principal.user_id if principal.kind == "end_user" else None


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "run_not_found", "message": "run not found"},
    )


@router.get("/runs")
async def list_runs(
    sessionId: str = Query(default=""),
    limit: int = Query(default=50),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    session_id = sessionId.strip()
    if len(session_id) > 128:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": "sessionId is too long"},
        )
    docs = await runs.list_runs(
        main_id=principal.main_id,
        session_id=session_id or None,
        user_id=_scope_user(principal),
        limit=limit,
    )
    return {"items": [runs.public_run(doc) for doc in docs]}


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    doc = await runs.get_run(
        run_id, main_id=principal.main_id, user_id=_scope_user(principal)
    )
    if doc is None:
        raise _not_found()
    return {"run": runs.public_run(doc)}
