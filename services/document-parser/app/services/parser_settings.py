"""Resolve the effective parsing backend configuration for one tenant.

Admin writes one document into document_parser_settings (kind=parsing) with
camelCase fields and encrypted keys. This module merges that document over the
environment defaults. DB/decrypt errors never break existing Docling parsing;
they simply leave the environment defaults in effect.
"""
from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)
COLLECTION = "document_parser_settings"
KIND = "parsing"


def _env_settings() -> dict[str, Any]:
    return {
        "provider": settings.parser_provider or "docling",
        "fallbackEnabled": bool(settings.parser_fallback_enabled),
        "mineruApi": {
            "enabled": bool(settings.mineru_api_key),
            "baseUrl": settings.mineru_api_base_url or "https://mineru.net",
            "apiKey": settings.mineru_api_key or "",
            "modelVersion": settings.mineru_api_model_version or "vlm",
            "language": "ch",
            "ocrMode": "auto",
            "enableFormula": True,
            "enableTable": True,
            "pollTimeoutSeconds": int(settings.mineru_poll_timeout_seconds or 300),
            "pollIntervalSeconds": float(settings.mineru_poll_interval_seconds or 2.0),
        },
        "mineruSelfHosted": {
            "enabled": bool(settings.mineru_self_hosted_base_url),
            "baseUrl": settings.mineru_self_hosted_base_url or "",
            "apiKey": settings.mineru_self_hosted_api_key or "",
            "tier": "auto",
            "ocrMode": "auto",
            "pollTimeoutSeconds": int(settings.mineru_poll_timeout_seconds or 300),
            "pollIntervalSeconds": float(settings.mineru_poll_interval_seconds or 2.0),
        },
        "mineruWebuiUrl": settings.mineru_webui_url or "",
    }


def _merge_section(default: dict[str, Any], stored: Any) -> dict[str, Any]:
    if not isinstance(stored, dict):
        return default
    merged = dict(default)
    for key in ("enabled", "baseUrl", "modelVersion", "language", "ocrMode", "enableFormula", "enableTable",
                "tier", "pollTimeoutSeconds", "pollIntervalSeconds"):
        if key in stored and stored[key] is not None:
            merged[key] = stored[key]
    encrypted = str(stored.get("apiKeyEncrypted") or "")
    if encrypted:
        try:
            from app.services.secret_codec import decrypt_admin_secret

            api_key = decrypt_admin_secret(encrypted)
            if api_key:
                merged["apiKey"] = api_key
        except Exception as exc:  # noqa: BLE001
            logger.warning("parser settings: MinerU key decrypt failed: %s", str(exc)[:120])
    return merged


def resolve_parsing_settings(main_id: str = "") -> dict[str, Any]:
    config = _env_settings()
    if not main_id:
        return config
    try:
        from app.core.db import get_db

        doc = get_db()[COLLECTION].find_one({"main_id": main_id, "kind": KIND})
    except Exception as exc:  # noqa: BLE001 - DB is optional for parsing settings
        logger.debug("parser settings: database unavailable, using environment: %s", str(exc)[:120])
        return config
    if not isinstance(doc, dict):
        return config
    if doc.get("provider"):
        config["provider"] = str(doc["provider"])
    if doc.get("fallbackEnabled") is not None:
        config["fallbackEnabled"] = bool(doc["fallbackEnabled"])
    config["mineruApi"] = _merge_section(config["mineruApi"], doc.get("mineruApi"))
    config["mineruSelfHosted"] = _merge_section(config["mineruSelfHosted"], doc.get("mineruSelfHosted"))
    if doc.get("mineruWebuiUrl") is not None:
        config["mineruWebuiUrl"] = str(doc["mineruWebuiUrl"] or "")
    return config
