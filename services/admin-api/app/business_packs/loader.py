"""Load and validate built-in business pack manifests."""
from __future__ import annotations

import json
from pathlib import Path

from .models import BusinessPackSpec

PACKS_DIR = Path(__file__).resolve().parent / "packs"


class PackDefinitionError(ValueError):
    pass


def load_pack_file(path: Path) -> BusinessPackSpec:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise PackDefinitionError(f"{path.name}: cannot read JSON ({type(exc).__name__})") from exc
    try:
        pack = BusinessPackSpec.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 - pydantic validation error
        raise PackDefinitionError(f"{path.name}: invalid business pack ({exc})") from exc
    if pack.id != path.stem:
        raise PackDefinitionError(f"{path.name}: pack id {pack.id!r} must equal file name")
    return pack


def list_packs() -> list[BusinessPackSpec]:
    if not PACKS_DIR.exists():
        return []
    return [load_pack_file(path) for path in sorted(PACKS_DIR.glob("*.json"))]


def get_pack(pack_id: str) -> BusinessPackSpec | None:
    key = str(pack_id or "").strip()
    if not key:
        return None
    for pack in list_packs():
        if pack.id == key:
            return pack
    return None


def pack_summary(pack: BusinessPackSpec) -> dict:
    presentation = pack.presentation
    return {
        "id": pack.id,
        "name": pack.name,
        "version": pack.version,
        "description": pack.description,
        "agentKey": pack.agentKey,
        "agentName": pack.agentName,
        "mode": pack.mode,
        "stages": len(pack.stages),
        "baseAgents": list(dict.fromkeys(stage.baseAgent for stage in pack.stages)),
        # WorkBuddy-style marketplace card fields (display only).
        "displayName": presentation.displayName or pack.name,
        "profession": presentation.profession,
        "displayDescription": presentation.displayDescription or pack.description,
        "avatar": presentation.avatar,
        "examplePrompts": list(presentation.examplePrompts) or list(pack.examples),
        # Declarative UI recipe: the kit name/theme plus the block palette and
        # bound library components the pack compiles against.
        "uiKit": {
            "name": pack.uiKit.name,
            "theme": pack.uiKit.theme,
            "blocks": list(pack.uiKit.blocks),
            "components": list(pack.uiKit.components),
        },
    }