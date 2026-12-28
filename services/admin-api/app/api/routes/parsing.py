"""Admin parsing provider settings and the native parsing workbench API."""
from __future__ import annotations

import datetime
import uuid
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_current_admin_user
from app.core.config import settings
from app.core.db import get_db
from app.repositories.model_repository import encrypt_secret, mask_secret

router = APIRouter()
COLLECTION = "document_parser_settings"
KIND = "parsing"
MAX_WORKBENCH_BYTES = 200 * 1024 * 1024


class MinerUApiInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    enabled: bool = False
    baseUrl: str = Field(default="https://mineru.net", max_length=500)
    apiKey: str = Field(default="", max_length=500)
    clearApiKey: bool = False
    modelVersion: str = Field(default="vlm", max_length=64)
    language: str = Field(default="ch", max_length=32)
    ocrMode: Literal["auto", "txt", "ocr"] = "auto"
    enableFormula: bool = True
    enableTable: bool = True
    pollTimeoutSeconds: int = Field(default=300, ge=30, le=1800)


class MinerUSelfHostedInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    enabled: bool = False
    baseUrl: str = Field(default="", max_length=500)
    apiKey: str = Field(default="", max_length=500)
    clearApiKey: bool = False
    tier: Literal["auto", "flash", "basic", "standard", "advanced"] = "auto"
    ocrMode: Literal["auto", "txt", "ocr"] = "auto"
    pollTimeoutSeconds: int = Field(default=300, ge=30, le=1800)


class ParsingSettingsInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    provider: Literal["docling", "mineru_api", "mineru_self_hosted", "auto"] = "docling"
    fallbackEnabled: bool = True
    mineruApi: MinerUApiInput = Field(default_factory=MinerUApiInput)
    mineruSelfHosted: MinerUSelfHostedInput = Field(default_factory=MinerUSelfHostedInput)
    mineruWebuiUrl: str = Field(default="", max_length=1000)


def _main_id(user: dict[str, Any]) -> str:
    return str(user.get("main_id") or "default")


def _default_doc(main_id: str) -> dict[str, Any]:
    return {
        "_id": f"{main_id}:__parsing_default__", "main_id": main_id, "kind": KIND,
        "provider": "docling", "fallbackEnabled": True,
        "mineruApi": {
            "enabled": False, "baseUrl": "https://mineru.net", "modelVersion": "vlm", "language": "ch",
            "ocrMode": "auto", "enableFormula": True, "enableTable": True, "pollTimeoutSeconds": 300,
        },
        "mineruSelfHosted": {
            "enabled": False, "baseUrl": "", "tier": "auto", "ocrMode": "auto", "pollTimeoutSeconds": 300,
        },
        "mineruWebuiUrl": "",
    }


def _sanitize(doc: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "provider": doc.get("provider") or "docling",
        "fallbackEnabled": bool(doc.get("fallbackEnabled", True)),
        "mineruApi": {}, "mineruSelfHosted": {},
        "mineruWebuiUrl": str(doc.get("mineruWebuiUrl") or ""),
        "updatedAt": str(doc.get("updated_at") or ""),
    }
    for key in ("mineruApi", "mineruSelfHosted"):
        source = doc.get(key) if isinstance(doc.get(key), dict) else {}
        target = result[key]
        for field in ("enabled", "baseUrl", "modelVersion", "language", "ocrMode", "enableFormula", "enableTable",
                      "tier", "pollTimeoutSeconds"):
            if field in source:
                target[field] = source[field]
        encrypted = str(source.get("apiKeyEncrypted") or "")
        target["apiKeyConfigured"] = bool(encrypted)
        target["apiKeyMasked"] = str(source.get("apiKeyMasked") or "") if encrypted else ""
    return result


def _merge_section(existing: dict[str, Any], incoming: BaseModel) -> dict[str, Any]:
    payload = incoming.model_dump(exclude={"apiKey", "clearApiKey"})
    current = dict(existing)
    cleaned = {key: (value.strip() if isinstance(value, str) else value) for key, value in payload.items()}
    current.update(cleaned)
    api_key = str(getattr(incoming, "apiKey", "") or "").strip()
    if getattr(incoming, "clearApiKey", False):
        current.pop("apiKeyEncrypted", None)
        current.pop("apiKeyMasked", None)
    elif api_key:
        current["apiKeyEncrypted"] = encrypt_secret(api_key)
        current["apiKeyMasked"] = mask_secret(api_key)
    return current


@router.get("/settings")
async def get_parsing_settings(current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    main_id = _main_id(current_user)
    doc = await get_db()[COLLECTION].find_one({"main_id": main_id, "kind": KIND})
    return {"settings": _sanitize(doc if isinstance(doc, dict) else _default_doc(main_id))}


@router.put("/settings")
async def put_parsing_settings(
    payload: ParsingSettingsInput,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    main_id = _main_id(current_user)
    db = get_db()
    existing = await db[COLLECTION].find_one({"main_id": main_id, "kind": KIND}) or _default_doc(main_id)
    if not isinstance(existing, dict):
        existing = _default_doc(main_id)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    doc = {
        "_id": str(existing.get("_id") or uuid.uuid4().hex),
        "main_id": main_id,
        "kind": KIND,
        "provider": payload.provider,
        "fallbackEnabled": bool(payload.fallbackEnabled),
        "mineruApi": _merge_section(existing.get("mineruApi") or {}, payload.mineruApi),
        "mineruSelfHosted": _merge_section(existing.get("mineruSelfHosted") or {}, payload.mineruSelfHosted),
        "mineruWebuiUrl": payload.mineruWebuiUrl.strip(),
        "updated_at": now,
        "updated_by": str(current_user.get("username") or ""),
    }
    await db[COLLECTION].update_one(
        {"main_id": main_id, "kind": KIND},
        {"$set": doc},
        upsert=True,
    )
    return {"settings": _sanitize(doc)}


@router.post("/workbench/parse")
async def parse_workbench(
    file: UploadFile = File(...),
    parser: str = Form(default=""),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Proxy one admin test upload to document-parser. Nothing is persisted."""
    filename = str(file.filename or "document").strip() or "document"
    content_type = file.content_type or "application/octet-stream"
    content = await file.read(MAX_WORKBENCH_BYTES + 1)
    await file.close()
    if not content:
        raise HTTPException(status_code=422, detail="uploaded file is empty")
    if len(content) > MAX_WORKBENCH_BYTES:
        raise HTTPException(status_code=413, detail="file exceeds the 200 MB workbench limit")
    base = str(settings.document_processing_base_url or "").rstrip("/")
    token = str(settings.document_processing_service_token or "")
    if not base:
        raise HTTPException(status_code=503, detail="document-parser base URL is not configured")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:
            response = await client.post(
                f"{base}/api/documents/parse-upload",
                data={"parser": parser, "mainId": _main_id(current_user)},
                files={"file": (filename, content, content_type)},
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="document-parser timed out while parsing the file") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"document-parser unavailable: {type(exc).__name__}") from exc
    if response.status_code >= 400:
        detail: Any = ""
        try:
            detail = response.json().get("detail")
        except Exception:  # noqa: BLE001
            detail = response.text[:500]
        status_code = 422 if response.status_code == 422 else 502
        raise HTTPException(status_code=status_code, detail=detail or f"document-parser HTTP {response.status_code}")
    data = response.json()
    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="document-parser returned an invalid response")
    return data
