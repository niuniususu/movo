"""Public theme-pack catalog.

Theme packs only change presentation: CSS token values live in
``apps/user-web/src/styles/theme/tokens.css`` and the registry in
``apps/user-web/src/theme/registry.ts``.  This endpoint exposes the *catalog*
(id / name / description) so embed hosts and admin UIs can bind a published
business agent to a theme without duplicating the list.

The manifest mirrors ``THEMES`` in the user-web registry.  A new theme pack
must be added in both places; ``apps/user-web/src/theme/check-themes.mjs``
fails when the two lists drift apart.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(tags=["themes"])

# Keep in sync with apps/user-web/src/theme/registry.ts (THEMES).
THEMES: tuple[dict[str, str], ...] = (
    {
        "id": "default",
        "name": "MOVO Default",
        "description": "接近现有观感的蓝白浅色主题",
    },
    {
        "id": "acme",
        "name": "Acme Forest",
        "description": "暖砂纸底、墨绿主色与深绿侧栏，圆角更大、阴影更暖",
    },
)


@router.get("/themes")
async def list_themes() -> dict[str, Any]:
    """Public theme pack catalog (no auth): ``{"themes":[{id,name,description}]}``."""
    return {"themes": [dict(theme) for theme in THEMES]}
