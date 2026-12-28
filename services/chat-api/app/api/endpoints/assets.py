"""Unified conversation asset API.

Reads are scoped by the same principal rules as artifacts: tenant always,
end-user id when the caller is an end user. Content is never returned as a
persisted signed URL; ``/content`` mints a fresh short-lived URL on every call
(or streams bytes for ``download=1``).
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse, Response

from app.api.principal import ApiPrincipal, require_api_principal
from app.assets import hub as asset_hub

router = APIRouter(tags=["assets"])


def _http_error(exc: asset_hub.AssetError) -> HTTPException:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    detail.update(exc.extra)
    return HTTPException(status_code=exc.status_code, detail=detail)


def _user_scope(principal: ApiPrincipal) -> str | None:
    return principal.user_id if principal.kind == "end_user" else None


def _parse_version(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_version", "message": "version must be a positive integer"}) from exc
    if value < 1:
        raise HTTPException(status_code=400, detail={"code": "invalid_version", "message": "version must be a positive integer"})
    return value


def _content_url(asset_id: str, version: int, *, download: bool = False) -> str:
    base = f"/api/assets/{quote(str(asset_id), safe='')}/versions/{int(version)}/content"
    return base + ("?download=1" if download else "")


@router.get("/assets")
async def list_assets(
    sessionId: str = Query(default=""),
    role: str = Query(default=""),
    limit: int = Query(default=100),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    try:
        rows = await asset_hub.get_hub().list_assets(
            main_id=principal.main_id, user_id=_user_scope(principal),
            session_id=sessionId.strip() or None, role=role.strip() or None,
            limit=max(1, min(int(limit or 100), 200)),
        )
    except asset_hub.AssetError as exc:
        raise _http_error(exc)
    return {"assets": [asset_hub.asset_public(row) for row in rows]}


@router.get("/assets/{asset_id}")
async def get_asset(
    asset_id: str,
    version: str | None = Query(default=None),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    hub = asset_hub.get_hub()
    version_no = _parse_version(version)
    try:
        asset = await hub.get_asset(asset_id, main_id=principal.main_id, user_id=_user_scope(principal))
        versions = await hub.list_versions(asset_id, main_id=principal.main_id, user_id=_user_scope(principal))
    except asset_hub.AssetError as exc:
        raise _http_error(exc)
    current = int(asset.get("current_version") or 0)
    chosen = version_no or current
    return {
        "asset": asset_hub.asset_public(asset),
        "versions": [asset_hub.version_public(row) for row in versions],
        "contentUrl": _content_url(str(asset["_id"]), chosen),
    }


@router.get("/assets/{asset_id}/versions/{version}/content")
async def get_asset_content(
    asset_id: str,
    version: str,
    download: bool = Query(default=False),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> Response:
    version_no = _parse_version(version)
    assert version_no is not None
    hub = asset_hub.get_hub()
    try:
        if not download:
            resolved = await hub.resolve_content(
                asset_id, version_no, main_id=principal.main_id, user_id=_user_scope(principal),
            )
            # Redirect to a URL signed just now; never cache or persist it.
            return RedirectResponse(url=str(resolved["url"]), status_code=302, headers={"Cache-Control": "no-store"})
        data = await hub.read_content(
            asset_id, version_no, main_id=principal.main_id, user_id=_user_scope(principal),
        )
        _asset, version_doc = await hub.get_version(
            asset_id, version_no, main_id=principal.main_id, user_id=_user_scope(principal),
        )
    except asset_hub.AssetError as exc:
        raise _http_error(exc)
    filename = str(version_doc.get("filename") or f"{asset_id}-v{version_no}")
    filename = "".join(ch for ch in filename if ch >= " " and ch not in '\r\n"\\') or "asset"
    encoded = quote(filename, safe="")
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Movo-Asset-Id": str(asset_id),
        "X-Movo-Asset-Version": str(version_no),
    }
    return Response(
        content=data,
        media_type=str(version_doc.get("mime") or "application/octet-stream"),
        headers=headers,
    )


@router.get("/assets/{asset_id}/exports")
async def list_asset_exports(
    asset_id: str,
    principal: ApiPrincipal = Depends(require_api_principal),
) -> dict[str, Any]:
    hub = asset_hub.get_hub()
    try:
        await hub.get_asset(asset_id, main_id=principal.main_id, user_id=_user_scope(principal))
        rows = await hub.list_exports(
            main_id=principal.main_id, source_asset_id=asset_id, user_id=_user_scope(principal),
        )
    except asset_hub.AssetError as exc:
        raise _http_error(exc)
    return {
        "exports": [
            {**asset_hub.asset_public(row), "contentUrl": _content_url(str(row["_id"]), int(row.get("current_version") or 1))}
            for row in rows
        ]
    }
