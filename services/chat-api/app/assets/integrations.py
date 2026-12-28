"""Adopt capability outputs into AssetHub through one stable seam.

Generators still write bytes to object storage. This module is the only place
that registers those bytes as conversation assets for capability results, so
new artifact-producing capabilities only need a small declarative entry here.
Registration is idempotent by object key and never re-uploads the bytes.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from pathlib import PurePosixPath
from typing import Any

from app.assets import hub as asset_hub

logger = logging.getLogger(__name__)

# Capabilities whose result is an output document/user deliverable. Inputs and
# parsed materials (document.parse, extract_resources, research.*) are not here.
_ARTIFACT_CAPABILITIES = frozenset({
    "artifact.table_generate", "artifact.export",
    "document.transform", "document.fill_form", "document.annotate",
    "document.pdf_retain_pages",
})
_RESOURCE_CAPABILITIES = frozenset({
    "document.parse", "document.extract_resources", "research.collect_url",
})
ADOPTABLE_CAPABILITIES = _ARTIFACT_CAPABILITIES | _RESOURCE_CAPABILITIES | frozenset({
    "image.generate", "data.run_script", "presentation.create", "content.produce",
})


def _base_ref(capability_ref: str) -> str:
    return str(capability_ref or "").split("@", 1)[0].strip()


def _dict_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _targets(base: str, result: dict[str, Any]) -> list[tuple[dict[str, Any], str, str]]:
    """Return ``(item, default_role, parent_object_path)`` in adoption order."""
    targets: list[tuple[dict[str, Any], str, str]] = []
    if base in _ARTIFACT_CAPABILITIES or base == "presentation.create":
        artifact = result.get("artifact")
        if isinstance(artifact, dict):
            targets.append((artifact, "deliverable", ""))
            if base == "presentation.create":
                bundle = artifact.get("bundle")
                if isinstance(bundle, dict):
                    parent_path = str(artifact.get("object_path") or "").strip()
                    for key in ("html_preview", "deck_ir_artifact"):
                        ref = bundle.get(key)
                        if isinstance(ref, dict) and str(ref.get("object_path") or "").strip():
                            targets.append((ref, "derived", parent_path))
        return targets
    if base == "image.generate":
        targets.extend((item, "deliverable", "") for item in _dict_items(result.get("assets")))
        targets.extend((item, "deliverable", "") for item in _dict_items(result.get("documents")))
        return targets
    if base == "data.run_script":
        targets.extend((item, "deliverable", "") for item in _dict_items(result.get("documents")))
        targets.extend((item, "deliverable", "") for item in _dict_items(result.get("images")))
        exported = result.get("exported_file")
        if isinstance(exported, dict):
            targets.extend((item, "deliverable", "") for item in _dict_items(exported.get("documents")))
            targets.extend((item, "deliverable", "") for item in _dict_items(exported.get("images")))
        return targets
    if base == "content.produce":
        targets.extend((item, "deliverable", "") for item in _dict_items(result.get("artifacts")))
        production = result.get("production")
        if isinstance(production, dict):
            targets.extend((item, "derived", "") for item in _dict_items(production.get("visual_assets")))
        return targets
    if base in _RESOURCE_CAPABILITIES:
        if base == "document.parse":
            for document in _dict_items(result.get("parsed_documents")):
                targets.extend((item, "derived", "") for item in _dict_items(document.get("embedded_images")))
        for key in ("images", "attachments", "downloaded_files"):
            targets.extend((item, "derived", "") for item in _dict_items(result.get(key)))
        bundle = result.get("resource_bundle")
        if isinstance(bundle, dict):
            for key in ("images", "attachments"):
                targets.extend((item, "derived", "") for item in _dict_items(bundle.get(key)))
        return targets
    return targets


def _object_path(item: dict[str, Any], hub: Any) -> str:
    direct = (item.get("object_path") or item.get("objectPath") or item.get("storage_path") or "").strip()
    if direct:
        return str(direct)
    url = str(item.get("url") or item.get("image_url") or "").strip()
    if not url:
        return ""
    try:
        return str(hub.storage.object_path_from_url(url) or "").strip()
    except Exception:  # external/data URLs are not owned storage objects
        return ""


def _role(item: dict[str, Any], default_role: str) -> str:
    lifecycle = str(item.get("lifecycle") or "").strip().lower()
    visibility = str(item.get("visibility") or "").strip().lower()
    if lifecycle == "intermediate" or visibility == "internal":
        return "derived"
    return default_role


def _filename(item: dict[str, Any], object_path: str) -> str:
    explicit = str(item.get("filename") or "").strip()
    return explicit or PurePosixPath(object_path).name


def _summary(item: dict[str, Any]) -> str:
    value = item.get("summary")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return str(item.get("source_url") or "").strip()


def _source_fields(item: dict[str, Any], parent_asset_id: str, parent_path: str) -> dict[str, Any]:
    if parent_asset_id:
        return {"source_asset_id": parent_asset_id, "source_version": 1, "relation": "part_of"}
    source = str(item.get("source_asset_id") or "").strip()
    if not source:
        return {}
    out: dict[str, Any] = {"source_asset_id": source}
    version = item.get("source_version")
    if isinstance(version, int) and version > 0:
        out["source_version"] = version
    relation = str(item.get("relation") or "").strip()
    if relation:
        out["relation"] = relation
    return out


async def adopt_capability_outputs(
    capability_ref: str,
    result: dict[str, Any],
    context: Any,
    *,
    hub: Any = None,
) -> dict[str, Any]:
    """Attach ``assetId``/``assetVersion`` to one successful capability result.

    Failures are reported on ``assetRegistrationFailures`` and logged; the
    generated bytes and descriptor remain usable by the caller regardless.
    """
    base = _base_ref(capability_ref)
    if base not in ADOPTABLE_CAPABILITIES or not isinstance(result, dict):
        return result
    if result.get("success") is False:
        return result
    try:
        active_hub = hub if hub is not None else asset_hub.get_hub()
    except Exception as exc:  # noqa: BLE001 - publishing must not break the tool
        result["assetRegistrationFailures"] = [{"error": str(exc)[:200]}]
        return result

    groups: OrderedDict[str, list[tuple[dict[str, Any], str, str]]] = OrderedDict()
    for item, default_role, parent_path in _targets(base, result):
        path = _object_path(item, active_hub)
        if not path:
            continue
        groups.setdefault(path, []).append((item, default_role, parent_path))
    if not groups:
        return result

    main_id = str(getattr(context, "tenant_id", "") or "default")
    session_id = str(getattr(context, "conversation_id", "") or "")
    user_id = str(getattr(context, "user_id", "") or "")
    message_id = str(getattr(context, "message_id", "") or "")
    tool_call_id = str(getattr(context, "action_id", "") or "")
    producer = {
        "type": "capability", "name": base, "capability": str(capability_ref),
        "version": "",
    }
    by_path: dict[str, tuple[str, int]] = {}
    failures: list[dict[str, str]] = []
    for path, group in groups.items():
        primary = group[0][0]
        existing_id = str(primary.get("assetId") or "").strip()
        if existing_id:
            try:
                version_value = int(primary.get("assetVersion") or 1)
            except (TypeError, ValueError):
                version_value = 1
            by_path[path] = (existing_id, version_value)
            for item, _role_default, _parent in group:
                item["assetId"] = existing_id
                item["assetVersion"] = version_value
            continue
        first_item, default_role, parent_path = group[0]
        role = _role(first_item, default_role)
        parent = by_path.get(parent_path) if parent_path else None
        filename = _filename(first_item, path)
        kwargs: dict[str, Any] = {
            "main_id": main_id,
            "role": role,
            "kind": str(first_item.get("kind") or "").strip() or asset_hub.infer_asset_kind(
                filename, str(first_item.get("content_type") or first_item.get("mime") or "")
            ),
            "title": str(first_item.get("title") or first_item.get("alt_text") or filename),
            "object_key": path,
            "mime": str(first_item.get("content_type") or first_item.get("mime") or ""),
            "filename": filename,
            "user_id": user_id,
            "session_id": session_id,
            "agent_key": base,
            "author": "agent",
            "summary": _summary(first_item),
            "producer": producer,
            "message_id": message_id or None,
            "tool_call_id": tool_call_id or None,
            "external_key": f"object:{path}",
        }
        kwargs.update(_source_fields(first_item, parent[0] if parent else "", parent_path))
        try:
            _asset, version_doc, _created = await active_hub.ensure_asset(**kwargs)
            asset_id = str(_asset.get("_id") or "")
            version_value = int(version_doc.get("version") or 1)
        except Exception as exc:  # noqa: BLE001 - keep the generated artifact usable
            logger.warning("asset registration failed for %s (%s): %s", base, path, str(exc)[:200])
            failures.append({"capability": base, "objectPath": path, "error": str(exc)[:200]})
            continue
        by_path[path] = (asset_id, version_value)
        for item, _role_default, _parent in group:
            item["assetId"] = asset_id
            item["assetVersion"] = version_value
    if failures:
        result["assetRegistrationFailures"] = failures
    return result


async def adopt_capability_result(
    capability_ref: str, result: dict[str, Any], context: Any, *, hub: Any = None,
) -> dict[str, Any]:
    return await adopt_capability_outputs(capability_ref, result, context, hub=hub)


__all__ = ["ADOPTABLE_CAPABILITIES", "adopt_capability_outputs", "adopt_capability_result"]
