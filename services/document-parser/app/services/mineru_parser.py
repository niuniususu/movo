"""MinerU HTTP providers: official cloud API and self-hosted v4.x Tasks API."""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

import httpx

from app.services.mineru_normalize import MinerUResultError, normalize_mineru_zip


class MinerUError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or code)


def _api_error(provider: str, stage: str, response: Any) -> MinerUError:
    detail = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            detail = str(payload.get("msg") or payload.get("message") or payload.get("error") or payload.get("detail") or "")[:300]
            error = payload.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message") or error.get("code") or detail)[:300]
    except Exception:  # noqa: BLE001
        detail = str(getattr(response, "text", "") or "")[:300]
    return MinerUError(f"{provider}_{stage}_failed", f"{provider} {stage} failed (HTTP {getattr(response, 'status_code', '?')}): {detail}")


def _json_body(response: Any, provider: str, stage: str) -> dict[str, Any]:
    if not (200 <= int(response.status_code) < 300):
        raise _api_error(provider, stage, response)
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001
        raise MinerUError(f"{provider}_{stage}_invalid_json", f"{provider} {stage} returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise MinerUError(f"{provider}_{stage}_invalid_json", f"{provider} {stage} returned a non-object response")
    return payload


def _download(client: Any, url: str, *, headers: dict[str, str] | None = None) -> bytes:
    if not url:
        raise MinerUError("mineru_missing_result_url", "MinerU did not return a result URL")
    response = client.get(url, headers=headers or {})
    if not (200 <= int(response.status_code) < 300):
        raise _api_error("mineru", "download_result", response)
    content = response.content
    if not isinstance(content, (bytes, bytearray)) or not content:
        raise MinerUError("mineru_empty_result", "MinerU result download is empty")
    return bytes(content)


def _same_origin(left: str, right: str) -> bool:
    a, b = urlsplit(left), urlsplit(right)
    return a.scheme == b.scheme and a.netloc == b.netloc


def _safe_filename(filename: str) -> str:
    value = str(filename or "document").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return value or "document"


def _poll_loop(
    *,
    provider: str,
    poll: Callable[[], tuple[str, Any]],
    timeout_seconds: float,
    poll_interval: float,
    sleep: Callable[[float], Any],
    monotonic: Callable[[], float],
) -> Any:
    deadline = monotonic() + max(1.0, float(timeout_seconds or 300))
    while True:
        state, payload = poll()
        if state == "done":
            return payload
        if state == "failed":
            message = ""
            if isinstance(payload, dict):
                error = payload.get("error")
                if isinstance(error, dict):
                    message = str(error.get("message") or error.get("code") or "")
                message = message or str(payload.get("err_msg") or payload.get("error") or "")
            raise MinerUError(f"{provider}_failed", f"{provider} parsing failed: {message or 'unknown error'}"[:500])
        if monotonic() >= deadline:
            raise MinerUError(f"{provider}_timeout", f"{provider} parsing timed out after {int(timeout_seconds)}s")
        sleep(max(0.01, float(poll_interval or 2.0)))


def _cloud_parse(
    client: Any, path: Path, filename: str, config: dict[str, Any], *, sleep: Callable[[float], Any],
    monotonic: Callable[[], float], chunk_size: int, chunk_overlap: int,
) -> dict[str, Any]:
    base = str(config.get("baseUrl") or "https://mineru.net").rstrip("/")
    api_key = str(config.get("apiKey") or "").strip()
    if not base or not api_key:
        raise MinerUError("mineru_api_not_configured", "MinerU official API key is not configured")
    auth = {"Authorization": f"Bearer {api_key}"}
    file_bytes = path.read_bytes()
    filename = _safe_filename(filename)
    payload = {
        "files": [{"name": filename, "data_id": f"movo-{uuid.uuid4().hex[:24]}"}],
        "model_version": str(config.get("modelVersion") or "vlm"),
        "language": str(config.get("language") or "ch"),
        "enable_formula": bool(config.get("enableFormula", True)),
        "enable_table": bool(config.get("enableTable", True)),
        "is_ocr": str(config.get("ocrMode") or "auto").lower() == "ocr",
    }
    created = _json_body(client.post(f"{base}/api/v4/file-urls/batch", headers=auth, json=payload), "mineru_api", "create_batch")
    if str(created.get("code")) not in {"0", "None"}:
        raise MinerUError("mineru_api_create_failed", f"MinerU API rejected the task: {created.get('msg') or created.get('message') or 'unknown'}"[:500])
    data = created.get("data") if isinstance(created.get("data"), dict) else {}
    batch_id = str(data.get("batch_id") or "")
    upload_urls = data.get("file_urls") or data.get("fileUrls") or []
    if not batch_id or not isinstance(upload_urls, list) or not upload_urls:
        raise MinerUError("mineru_api_create_failed", "MinerU API response did not include batch_id and file_urls")
    upload = client.put(str(upload_urls[0]), content=file_bytes)
    if not (200 <= int(upload.status_code) < 300):
        raise _api_error("mineru_api", "upload", upload)

    def poll() -> tuple[str, Any]:
        response = client.get(f"{base}/api/v4/extract-results/batch/{batch_id}", headers=auth)
        body = _json_body(response, "mineru_api", "poll")
        if str(body.get("code")) not in {"0", "None"}:
            raise MinerUError("mineru_api_poll_failed", str(body.get("msg") or body.get("message") or "MinerU API poll failed")[:500])
        result_data = body.get("data") if isinstance(body.get("data"), dict) else {}
        results = result_data.get("extract_result")
        if isinstance(results, dict):
            results = [results]
        if not isinstance(results, list) or not results:
            return "pending", {}
        first = results[0] if isinstance(results[0], dict) else {}
        state = str(first.get("state") or "").lower()
        if state == "done":
            return "done", first
        if state == "failed":
            return "failed", first
        return state or "pending", first

    result = _poll_loop(
        provider="mineru_api", poll=poll, timeout_seconds=float(config.get("pollTimeoutSeconds") or 300),
        poll_interval=float(config.get("pollIntervalSeconds") or 2.0), sleep=sleep, monotonic=monotonic,
    )
    zip_bytes = _download(client, str(result.get("full_zip_url") or ""))
    normalized = normalize_mineru_zip(
        zip_bytes, provider="mineru_api", parser_version=str(result.get("parser_version") or ""),
        model_version=str(config.get("modelVersion") or ""), chunk_size=chunk_size, chunk_overlap=chunk_overlap,
    )
    normalized["raw"]["mineru"]["batchId"] = batch_id
    return normalized


def _self_hosted_parse(
    client: Any, path: Path, filename: str, config: dict[str, Any], *, sleep: Callable[[float], Any],
    monotonic: Callable[[], float], chunk_size: int, chunk_overlap: int,
) -> dict[str, Any]:
    base = str(config.get("baseUrl") or "").rstrip("/")
    if not base:
        raise MinerUError("mineru_self_hosted_not_configured", "MinerU self-hosted API base URL is not configured")
    api_key = str(config.get("apiKey") or "").strip()
    api_headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    file_bytes = path.read_bytes()
    filename = _safe_filename(filename)
    create_payload: dict[str, Any] = {
        "files": [{"file_name": filename, "bytes": len(file_bytes)}],
        "ocr_mode": str(config.get("ocrMode") or "auto"),
        "output_formats": ["default"],
    }
    tier = str(config.get("tier") or "auto")
    if tier in {"flash", "basic", "standard", "advanced"}:
        create_payload["tier"] = tier
    creation = _json_body(client.post(
        f"{base}/v1/tasks", headers=api_headers, json=create_payload,
    ), "mineru_self_hosted", "create_task")
    task_id = str(creation.get("task_id") or "")
    files = creation.get("files")
    if not task_id or not isinstance(files, list) or not files:
        raise MinerUError("mineru_self_hosted_create_failed", "MinerU self-hosted API response did not include task_id/files")
    upload = files[0].get("upload") if isinstance(files[0], dict) else None
    if isinstance(upload, dict) and upload.get("url"):
        upload_headers = {str(k): str(v) for k, v in (upload.get("headers") or {}).items()}
        if api_key and _same_origin(str(upload["url"]), base):
            upload_headers.setdefault("Authorization", f"Bearer {api_key}")
        put = client.put(str(upload["url"]), content=file_bytes, headers=upload_headers)
        if not (200 <= int(put.status_code) < 300):
            raise _api_error("mineru_self_hosted", "upload", put)

    def poll() -> tuple[str, Any]:
        response = client.get(f"{base}/v1/tasks/{quote(task_id, safe='')}", headers=api_headers)
        body = _json_body(response, "mineru_self_hosted", "poll")
        task_files = body.get("files") if isinstance(body.get("files"), list) else []
        first = task_files[0] if task_files and isinstance(task_files[0], dict) else {}
        file_state = str(first.get("status") or body.get("status") or "").lower()
        if file_state == "completed":
            return "done", first
        if file_state in {"failed", "canceled", "cancelled"}:
            return "failed", first or body
        return file_state or "pending", first

    result = _poll_loop(
        provider="mineru_self_hosted", poll=poll, timeout_seconds=float(config.get("pollTimeoutSeconds") or 300),
        poll_interval=float(config.get("pollIntervalSeconds") or 2.0), sleep=sleep, monotonic=monotonic,
    )
    zip_bytes = _download(client, str(result.get("result_url") or ""), headers=api_headers if _same_origin(str(result.get("result_url") or ""), base) else {})
    parse_meta = result.get("parse") if isinstance(result.get("parse"), dict) else {}
    normalized = normalize_mineru_zip(
        zip_bytes, provider="mineru_self_hosted", parser_version=str(parse_meta.get("parser_version") or ""),
        model_version=str(parse_meta.get("tier") or config.get("tier") or ""), chunk_size=chunk_size, chunk_overlap=chunk_overlap,
    )
    normalized["raw"]["mineru"]["taskId"] = task_id
    return normalized


def parse_with_mineru(
    path: Path,
    filename: str,
    *,
    provider: str,
    config: dict[str, Any],
    client: Any | None = None,
    sleep: Callable[[float], Any] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    chunk_size: int = 1500,
    chunk_overlap: int = 80,
) -> Any:
    """Call one MinerU provider and return a ParsedDocument. Never called for Docling."""
    from app.services.document_parsing_service import ParsedDocument

    owned = client is None
    request_timeout = max(60.0, float(config.get("pollTimeoutSeconds") or 300))
    http = client or httpx.Client(timeout=httpx.Timeout(request_timeout, connect=15.0), follow_redirects=True)
    try:
        try:
            if provider == "mineru_api":
                normalized = _cloud_parse(http, Path(path), filename, config, sleep=sleep, monotonic=monotonic,
                                          chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            elif provider == "mineru_self_hosted":
                normalized = _self_hosted_parse(http, Path(path), filename, config, sleep=sleep, monotonic=monotonic,
                                                chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            else:
                raise MinerUError("mineru_unknown_provider", f"Unknown MinerU provider: {provider}")
        except (MinerUError, MinerUResultError, httpx.HTTPError) as exc:
            if isinstance(exc, MinerUError):
                raise
            raise MinerUError(f"{provider}_request_failed", str(exc)[:400]) from exc
    finally:
        if owned:
            http.close()
    return ParsedDocument(
        markdown=normalized["markdown"],
        raw=normalized["raw"],
        raw_chunks=normalized["raw_chunks"],
    )
