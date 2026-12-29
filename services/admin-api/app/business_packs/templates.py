"""Business template market: built-in packs plus tenant-saved custom templates.

A template is a reusable snapshot of a validated business pack manifest. Built-in
templates are the read-only packs shipped with the admin API; custom templates
live in the ``business_pack_templates`` collection. Installing a template clones
its manifest under a new identity and returns it as a draft (nothing is persisted
until the operator applies it through the existing apply-draft flow).
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .loader import list_packs
from .models import BusinessPackSpec, PackCloneRequest

TEMPLATES_COLLECTION = "business_pack_templates"
CUSTOM_PREFIX = "custom-"
MAX_TAGS = 20
MAX_TAG_CHARS = 40


class TemplateError(ValueError):
    """Domain error carrying the HTTP status and stable code the route returns."""

    def __init__(self, message: str, *, code: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class SaveTemplateRequest(BaseModel):
    """Save a template from a draft manifest (``pack``) or a saved pack id."""

    model_config = ConfigDict(extra="forbid")

    packId: str | None = Field(default=None, max_length=128)
    pack: BusinessPackSpec | None = None
    name: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)


class InstallTemplateRequest(PackCloneRequest):
    """Identity of the new business pack draft created by installing a template."""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_tags(tags: list[Any] | None) -> list[str]:
    out: list[str] = []
    for raw in tags or []:
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if not text:
            continue
        if len(text) > MAX_TAG_CHARS:
            raise TemplateError(
                f"tag is too long (max {MAX_TAG_CHARS} characters): {text[:20]}...",
                code="template_invalid_tag",
                status_code=422,
            )
        if text not in out:
            out.append(text)
    if len(out) > MAX_TAGS:
        raise TemplateError(f"at most {MAX_TAGS} tags are allowed", code="template_invalid_tag", status_code=422)
    return out


def _builtin_tags(pack: BusinessPackSpec) -> list[str]:
    tags: list[str] = []
    profession = str(pack.presentation.profession or "").strip()
    if profession:
        tags.append(profession)
    categories = pack.domain.get("categories") if isinstance(pack.domain, dict) else None
    if isinstance(categories, list):
        for item in categories:
            if isinstance(item, str) and item.strip() and item.strip() not in tags:
                tags.append(item.strip())
    return tags[:MAX_TAGS]


def _preview(pack: BusinessPackSpec) -> dict[str, Any]:
    return {
        "id": pack.id,
        "name": pack.name,
        "version": pack.version,
        "agentKey": pack.agentKey,
        "agentName": pack.agentName,
        "mode": pack.mode,
        "profession": pack.presentation.profession,
        "displayName": pack.presentation.displayName or pack.name,
        "avatar": pack.presentation.avatar,
        "examplePrompts": list(pack.presentation.examplePrompts) or list(pack.examples),
        "stages": [{"id": stage.id, "title": stage.title, "role": stage.role} for stage in pack.stages],
        "requires": [item.model_dump() for item in pack.requires],
    }


def summarize_template(
    pack: BusinessPackSpec,
    *,
    template_id: str,
    source: str,
    tags: list[str] | None = None,
    created_at: str = "",
    updated_at: str = "",
    created_by: str = "",
) -> dict[str, Any]:
    """Marketplace card for one template (same shape for built-in and custom)."""
    return {
        "id": template_id,
        "name": pack.name,
        "displayName": pack.presentation.displayName or pack.name,
        "description": pack.presentation.displayDescription or pack.description,
        "version": pack.version,
        "source": source,
        "stages": len(pack.stages),
        "tags": list(tags or []),
        "profession": pack.presentation.profession,
        "avatar": pack.presentation.avatar,
        "uiKit": {
            "name": pack.uiKit.name,
            "theme": pack.uiKit.theme,
            "blocks": list(pack.uiKit.blocks),
            "components": list(pack.uiKit.components),
        },
        "packPreview": _preview(pack),
        "createdAt": created_at,
        "updatedAt": updated_at,
        "createdBy": created_by,
    }


def builtin_templates() -> list[dict[str, Any]]:
    """Read-only templates derived from the packs shipped with admin-api."""
    return [
        summarize_template(pack, template_id=pack.id, source="builtin", tags=_builtin_tags(pack))
        for pack in list_packs()
    ]


def _custom_document(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize one stored custom template row into a template summary."""
    if not isinstance(row, dict):
        return None
    raw_pack = row.get("pack")
    if not isinstance(raw_pack, dict):
        return None
    try:
        pack = BusinessPackSpec.model_validate(raw_pack)
    except Exception:  # noqa: BLE001 - stored snapshot no longer matches the schema
        return None
    template_id = str(row.get("_id") or "")
    if not template_id:
        return None
    summary = summarize_template(
        pack,
        template_id=template_id,
        source="custom",
        tags=[str(item) for item in (row.get("tags") or []) if str(item).strip()],
        created_at=str(row.get("created_at") or ""),
        updated_at=str(row.get("updated_at") or ""),
        created_by=str(row.get("created_by") or ""),
    )
    if row.get("name"):
        summary["name"] = str(row["name"])
    if row.get("description"):
        summary["description"] = str(row["description"])
    return summary


async def list_templates(db: Any, main_id: str) -> list[dict[str, Any]]:
    """Built-in templates first, then the tenant's custom templates (newest first)."""
    templates = builtin_templates()
    rows = await db[TEMPLATES_COLLECTION].find({"main_id": str(main_id)}).to_list(length=500)
    custom = [item for item in (_custom_document(row) for row in rows or []) if item is not None]
    custom.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    return [*templates, *custom]


def _new_template_id() -> str:
    return f"{CUSTOM_PREFIX}{uuid.uuid4().hex[:16]}"


async def save_template(
    db: Any,
    main_id: str,
    pack: BusinessPackSpec,
    *,
    name: str = "",
    description: str = "",
    tags: list[str] | None = None,
    created_by: str = "",
) -> dict[str, Any]:
    """Persist a validated pack snapshot as a custom template for one tenant."""
    clean_name = (name or "").strip() or pack.name
    if len(clean_name) > 120:
        raise TemplateError("template name is too long (max 120 characters)", code="template_invalid_name", status_code=422)
    clean_description = (description or "").strip() or pack.presentation.displayDescription or pack.description
    if len(clean_description) > 1000:
        raise TemplateError("template description is too long (max 1000 characters)", code="template_invalid_description", status_code=422)
    clean_tags = _clean_tags(tags)
    now = _now()
    template_id = _new_template_id()
    doc = {
        "_id": template_id,
        "main_id": str(main_id),
        "name": clean_name,
        "description": clean_description,
        "tags": clean_tags,
        "version": pack.version,
        "pack": pack.model_dump(),
        "created_by": created_by,
        "created_at": now,
        "updated_at": now,
    }
    await db[TEMPLATES_COLLECTION].insert_one(doc)
    return summarize_template(
        pack,
        template_id=template_id,
        source="custom",
        tags=clean_tags,
        created_at=now,
        updated_at=now,
        created_by=created_by,
    ) | {"name": clean_name, "description": clean_description}


async def get_template_record(db: Any, main_id: str, template_id: str) -> dict[str, Any]:
    """Resolve a template id to ``{id, source, pack}`` (built-in or custom)."""
    key = str(template_id or "").strip()
    if not key:
        raise TemplateError("template not found", code="template_not_found", status_code=404)
    if not key.startswith(CUSTOM_PREFIX):
        for pack in list_packs():
            if pack.id == key:
                return {"id": key, "source": "builtin", "pack": pack}
        raise TemplateError(f"template '{key}' not found", code="template_not_found", status_code=404)
    row = await db[TEMPLATES_COLLECTION].find_one({"_id": key, "main_id": str(main_id)})
    if not isinstance(row, dict):
        raise TemplateError(f"template '{key}' not found", code="template_not_found", status_code=404)
    try:
        pack = BusinessPackSpec.model_validate(row.get("pack"))
    except Exception as exc:  # noqa: BLE001 - stored snapshot no longer matches the schema
        raise TemplateError(
            f"template '{key}' is no longer valid against the current manifest schema",
            code="template_corrupt",
            status_code=409,
        ) from exc
    return {"id": key, "source": "custom", "pack": pack}


def instantiate_template(
    source_pack: BusinessPackSpec,
    template_id: str,
    payload: InstallTemplateRequest,
    *,
    reserved_pack_ids: list[str] | None = None,
    existing_agent_key: str = "",
) -> BusinessPackSpec:
    """Clone a template manifest under the requested new identity (no persistence)."""
    reserved = set(reserved_pack_ids or [])
    if payload.id in reserved:
        raise TemplateError(
            f"business pack id '{payload.id}' already exists; choose another id",
            code="template_id_conflict",
            status_code=409,
        )
    if existing_agent_key and existing_agent_key == payload.agentKey:
        raise TemplateError(
            f"business agent key '{payload.agentKey}' already exists; choose another agentKey",
            code="template_agent_key_conflict",
            status_code=409,
        )
    clone = source_pack.model_copy(update={
        "id": payload.id,
        "name": payload.name,
        "agentKey": payload.agentKey,
        "agentName": payload.agentName,
        "version": payload.version,
    })
    try:
        return BusinessPackSpec.model_validate(clone.model_dump())
    except Exception as exc:  # noqa: BLE001 - pydantic validation error
        raise TemplateError(
            f"installed manifest is invalid: {exc}",
            code="template_install_invalid",
            status_code=422,
        ) from exc


async def delete_template(db: Any, main_id: str, template_id: str) -> dict[str, Any]:
    """Delete a custom template owned by the tenant; built-in templates are read-only."""
    key = str(template_id or "").strip()
    if not key:
        raise TemplateError("template not found", code="template_not_found", status_code=404)
    if not key.startswith(CUSTOM_PREFIX):
        raise TemplateError(
            "built-in templates are read-only and cannot be deleted",
            code="template_builtin_readonly",
            status_code=403,
        )
    existing = await db[TEMPLATES_COLLECTION].find_one({"_id": key, "main_id": str(main_id)})
    if not isinstance(existing, dict):
        raise TemplateError(f"template '{key}' not found", code="template_not_found", status_code=404)
    await db[TEMPLATES_COLLECTION].delete_one({"_id": key, "main_id": str(main_id)})
    return {"deleted": True, "id": key}


__all__ = [
    "CUSTOM_PREFIX",
    "InstallTemplateRequest",
    "SaveTemplateRequest",
    "TEMPLATES_COLLECTION",
    "TemplateError",
    "builtin_templates",
    "delete_template",
    "get_template_record",
    "instantiate_template",
    "list_templates",
    "save_template",
    "summarize_template",
]
