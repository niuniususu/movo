"""Unified conversation asset and file management.

The public surface is intentionally small: callers create/append assets,
link them to conversations, and resolve fresh signed content URLs. Storage
and metadata live behind :class:`app.assets.hub.AssetHub`.
"""
from .hub import (
    ASSETS,
    ASSET_ID_PREFIX,
    LINKS,
    ROLES,
    VERSIONS,
    AssetError,
    AssetHub,
    add_version,
    asset_public,
    create_asset,
    ensure_asset,
    get_asset,
    get_hub,
    get_or_create_export,
    infer_asset_kind,
    list_assets,
    resolve_content,
    version_public,
)

__all__ = [
    "ASSETS", "ASSET_ID_PREFIX", "LINKS", "ROLES", "VERSIONS",
    "AssetError", "AssetHub", "add_version", "asset_public", "create_asset", "ensure_asset",
    "get_asset", "get_hub", "get_or_create_export", "infer_asset_kind", "list_assets",
    "resolve_content", "version_public",
]
