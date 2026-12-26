"""Admin routes for the unified tool catalog (T-0106a).

Mounted **before** the legacy ``/tools`` router so ``GET /tools/catalog`` is not
captured by ``GET /tools/{tool_id}``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps import get_current_admin_user
from app.api.routes.tools import (
    ToolPatchPayload,
    delete_tool as delete_existing_tool,
    patch_tool as patch_existing_tool,
)
from app.services.tool_catalog import (
    build_tool_catalog,
    find_catalog_item,
    set_base_tool_enabled,
)

router = APIRouter()


class CatalogTogglePayload(BaseModel):
    enabled: bool


def _main_id(user: dict[str, Any]) -> str:
    return str(user.get("main_id") or "default")


def _username(user: dict[str, Any]) -> str:
    return str(user.get("username") or "")


@router.get("/catalog")
async def get_tool_catalog(current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    return await build_tool_catalog(_main_id(current_user))


@router.patch("/catalog/{key:path}")
async def set_tool_catalog_enabled(
    key: str,
    payload: CatalogTogglePayload,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Enable/disable one catalog entry.

    * base: upsert ``tool_controls`` for the internal compiled name.
    * business: reuse the existing external-tool PATCH (status + MCP config
      validation) so turning a tool on cannot bypass activation checks.
    * plugin: managed on the plugin page; 400 here.
    """
    main_id = _main_id(current_user)
    catalog = await build_tool_catalog(main_id)
    item = find_catalog_item(catalog, key)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工具不存在")
    layer = item.get("layer")
    if layer == "plugin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="插件工具请在插件页启停：/dsh-plugins",
        )
    if not item.get("toggleable"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该工具不支持在此启停")
    if layer == "base":
        control_name = str(item.get("controlName") or "")
        if not control_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="基础工具缺少控制名")
        await set_base_tool_enabled(main_id, control_name, payload.enabled, _username(current_user))
    elif layer == "business":
        tool_id = str(item.get("toolId") or "")
        if not tool_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工具连接不存在")
        await patch_existing_tool(
            tool_id,
            ToolPatchPayload(status="active" if payload.enabled else "disabled"),
            current_user,
        )
    else:  # pragma: no cover - defensive
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未知的工具类型")

    fresh = await build_tool_catalog(main_id)
    updated = find_catalog_item(fresh, key)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工具不存在")
    return updated


@router.delete("/catalog/{key:path}")
async def delete_tool_catalog_item(
    key: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    """Delete a business tool; base/plugin tools can only be disabled/managed elsewhere."""
    main_id = _main_id(current_user)
    catalog = await build_tool_catalog(main_id)
    item = find_catalog_item(catalog, key)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工具不存在")
    layer = item.get("layer")
    if layer == "base":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="基础工具不可删除，可停用")
    if layer == "plugin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="插件工具不可在此删除，请在插件页卸载对应插件",
        )
    tool_id = str(item.get("toolId") or "")
    if not tool_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工具连接不存在")
    # Reuse the legacy delete endpoint: same knowledge-base reference 409 and
    # resource-lifecycle notification as the tool editor.
    result = await delete_existing_tool(tool_id, current_user)
    return {"deleted": True, "key": key, "id": str((result or {}).get("id") or tool_id)}
