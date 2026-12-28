"""Multi-format export for editable HTML artifacts (md / docx / pdf).

Routes (chat-api ``/api`` prefix):

* ``GET /artifacts/{artifact_id}/export?format=md|docx|pdf&version=n``

Auth and version resolution mirror ``artifact_documents.download_artifact``:
``main_id`` always, plus ``user_id`` for end-user principals. Markdown is
rendered in-process (``app.movo_ui.html_export``); docx/pdf are delegated to
the host web-infra bridge (``POST /doc/export``), which returns a JSON
receipt with a ``/files/...`` URL that is fetched back as bytes. Script
elements are stripped before the HTML is handed to the bridge (headless Chrome
would otherwise hang on blocking scripts during PDF printing).

Upstream failures are reported as HTTP 503 with
``detail={"code": "export_unavailable", "message": ...}``.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.api.principal import ApiPrincipal, require_api_principal
from app.assets import hub as asset_hub
from app.core.config import get_settings
from app.movo_ui import artifact_docs as docs
from app.movo_ui.html_export import export_filename, html_to_markdown, strip_scripts

logger = logging.getLogger(__name__)

router = APIRouter(tags=["artifacts"])

EXPORT_FORMATS = ("md", "docx", "pdf")
RENDERER_VERSIONS = {"md": "html_export_v1", "docx": "web_infra_docx_v1", "pdf": "web_infra_pdf_v1"}
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MEDIA_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "docx": DOCX_MEDIA_TYPE,
    "pdf": "application/pdf",
}
# Host-side docx generation (python-docx) is quick; pdf goes through headless
# Chrome, which needs a generous budget.
BRIDGE_TIMEOUTS = {"docx": 60.0, "pdf": 120.0}
FILE_FETCH_TIMEOUT = 30.0
EXPORT_UNAVAILABLE_MESSAGE = "文档导出服务暂时不可用，请稍后重试。"


def _http_error(exc: docs.ArtifactError) -> HTTPException:
    detail: dict[str, Any] = {"code": exc.code, "message": exc.message}
    detail.update(exc.extra)
    return HTTPException(status_code=exc.status_code, detail=detail)


def _fail(status_code: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)


def _user_scope(principal: ApiPrincipal) -> str | None:
    return principal.user_id if principal.kind == "end_user" else None


def _parse_version(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("version must be an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("version must be an integer")
    return int(value)


def _web_infra_url() -> str:
    configured = str(getattr(get_settings(), "MOVO_WEB_INFRA_URL", "") or "").strip()
    return (configured or "http://host.docker.internal:17896").rstrip("/")


def _export_unavailable(reason: str) -> HTTPException:
    logger.warning("artifact export unavailable: %s", reason)
    return _fail(503, "export_unavailable", EXPORT_UNAVAILABLE_MESSAGE)


def _attachment_headers(filename: str) -> dict[str, str]:
    encoded = quote(filename, safe="")
    return {
        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
        "Cache-Control": "no-store",
        # Never sniff/render exported bytes inline.
        "X-Content-Type-Options": "nosniff",
    }


async def _export_via_bridge(fmt: str, html: str, title: str, stem: str) -> bytes:
    """Ask the web-infra bridge to render docx/pdf, then fetch the produced bytes."""
    base_url = _web_infra_url()
    payload = {"format": fmt, "content": html, "title": title, "filename": stem}
    timeout = httpx.Timeout(BRIDGE_TIMEOUTS[fmt], connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            resp = await client.post(f"{base_url}/doc/export", json=payload)
            if resp.status_code != 200:
                raise _export_unavailable(f"bridge POST /doc/export returned HTTP {resp.status_code}")
            try:
                result = resp.json()
            except ValueError as exc:
                raise _export_unavailable(f"bridge returned non-JSON body: {exc}") from exc
            if not isinstance(result, dict) or not result.get("ok"):
                error = result.get("error") if isinstance(result, dict) else None
                raise _export_unavailable(f"bridge reported failure for {fmt}: {error or result!r}")
            url = str(result.get("url") or "").strip()
            if not url:
                raise _export_unavailable("bridge response has no file url")
            file_resp = await client.get(url, timeout=httpx.Timeout(FILE_FETCH_TIMEOUT, connect=10.0))
            if file_resp.status_code != 200:
                raise _export_unavailable(f"bridge file fetch returned HTTP {file_resp.status_code}")
            data = file_resp.content
    except HTTPException:
        raise
    except httpx.TimeoutException as exc:
        raise _export_unavailable(f"bridge timed out for {fmt}: {exc!r}") from exc
    except httpx.HTTPError as exc:
        raise _export_unavailable(f"bridge request failed for {fmt}: {exc!r}") from exc
    if not data:
        raise _export_unavailable("bridge file fetch returned an empty body")
    return data


@router.get("/artifacts/{artifact_id}/export")
async def export_artifact(
    artifact_id: str,
    fmt: str = Query(default="", alias="format"),
    version: str | None = Query(default=None),
    principal: ApiPrincipal = Depends(require_api_principal),
) -> Response:
    fmt = str(fmt or "").strip().lower()
    if fmt not in EXPORT_FORMATS:
        raise _fail(400, "invalid_format", "format must be one of: md, docx, pdf")
    try:
        artifact = await docs.get_artifact(
            artifact_id, main_id=principal.main_id, user_id=_user_scope(principal)
        )
        if version is None or str(version).strip() == "":
            version_no = int(artifact.get("current_version") or 0)
        else:
            version_no = _parse_version(version)
            if version_no < 1:
                raise ValueError("version must be >= 1")
        _, version_doc = await docs.get_version(
            artifact_id,
            version_no,
            main_id=principal.main_id,
            user_id=_user_scope(principal),
        )
    except ValueError:
        raise _fail(400, "invalid_version", "version must be a positive integer")
    except docs.ArtifactError as exc:
        raise _http_error(exc)

    title = str(artifact.get("title") or "artifact")
    html = str(version_doc.get("html") or "")
    filename = export_filename(title, fmt)
    headers = _attachment_headers(filename)

    stem = filename[: -len(f".{fmt}")] if filename.endswith(f".{fmt}") else filename

    async def render() -> bytes:
        if fmt == "md":
            return html_to_markdown(html).encode("utf-8")
        # Headless Chrome prints HTML as-is: drop <script> so a blocking script
        # (alert / infinite loop) cannot hang the bridge until its PDF timeout.
        bridge_html = strip_scripts(html)
        return await _export_via_bridge(fmt, bridge_html, title, stem)

    source_asset_id = str(artifact.get("asset_id") or artifact.get("_id") or "")
    try:
        export_asset, export_version, cached = await asset_hub.get_hub().get_or_create_export(
            main_id=principal.main_id,
            user_id=str(artifact.get("user_id") or ""),
            session_id=str(artifact.get("session_id") or ""),
            source_asset_id=source_asset_id,
            source_version=version_no,
            fmt=fmt,
            renderer_version=RENDERER_VERSIONS[fmt],
            render=render,
            title=filename,
            filename=filename,
            mime=MEDIA_TYPES[fmt],
            options_digest="",
        )
        data = await asset_hub.get_hub().read_content(
            export_asset["_id"], export_version["version"],
            main_id=principal.main_id, user_id=str(artifact.get("user_id") or "") or None,
        )
    except asset_hub.AssetError as exc:
        raise _fail(exc.status_code, exc.code, exc.message)
    headers["X-Movo-Asset-Id"] = str(export_asset.get("_id") or "")
    headers["X-Movo-Asset-Version"] = str(export_version.get("version") or "")
    headers["X-Movo-Export-Cached"] = "1" if cached else "0"
    headers["Access-Control-Expose-Headers"] = (
        "X-Movo-Asset-Id, X-Movo-Asset-Version, X-Movo-Export-Cached, Content-Disposition"
    )
    return Response(content=data, media_type=MEDIA_TYPES[fmt], headers=headers)
