"""Resolve a manually selected, policy-authorized Skill at the API boundary."""

from __future__ import annotations

from typing import Any, Literal

from app.enterprise_capabilities.content.styles import is_writing_style

from .catalog import SkillCatalog


async def require_selected_skill(
    catalog: SkillCatalog,
    *,
    skill_id: str,
    tenant_id: str,
    user_id: str,
) -> tuple[Literal["writing_style", "skill"], dict[str, Any]]:
    # Organization Skills are exposed to the runtime as ``org_skill:<id>`` while
    # the admin API / business-agent bindings use the raw Mongo id. Accept both
    # spellings; the returned row carries the canonical runtime id.
    wanted = {skill_id}
    if not skill_id.startswith("org_skill:"):
        wanted.add("org_skill:" + skill_id)
    selected = next(
        (item for item in await catalog.list_enabled(tenant_id, user_id) if str(item.get("id") or "") in wanted),
        None,
    )
    if selected is None:
        raise LookupError("选择的 Skill 不存在、已停用或当前岗位不可用")
    return ("writing_style" if is_writing_style(selected) else "skill"), selected
