"""Server-side stash for the raw movo.ui directives of a tool result.

Tool results travel back to the kernel as text: ``compact_tool_result`` drops
heavy keys such as ``html`` once a result exceeds the byte budget, and very
long event texts are cut by the runtime transport as well.  A movo.ui
``artifact`` directive carries the whole editable HTML inside ``data.html``;
losing it makes ``normalize_directive`` reject the directive and the artifact
silently disappears (the four small review blocks still survive).

We therefore keep the raw directive on the server the moment a tool finishes
and let the turn projector read it back by tool call id (the kernel tool call
id is the enterprise action id).  The stash is best effort and never raises;
records expire after a day.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.db import get_db

logger = logging.getLogger(__name__)

COLLECTION = "movo_ui_deferred_directives"
TTL_SECONDS = 24 * 3600

_index_ready = False


def _extract_raw_directives(result: Any) -> dict[str, Any] | None:
    if not isinstance(result, dict):
        return None
    primary = result.get("__movo_ui")
    extras = result.get("__movo_ui_extra")
    if primary is None and extras is None:
        return None
    return {"__movo_ui": primary, "__movo_ui_extra": extras if extras is not None else []}


async def _ensure_index(collection: Any) -> None:
    global _index_ready
    if _index_ready:
        return
    try:
        await collection.create_index("expires_at", expireAfterSeconds=0)
        _index_ready = True
    except Exception:  # noqa: BLE001 - TTL cleanup is optional
        logger.warning("movo.ui deferred directive TTL index failed", exc_info=True)


async def stash_tool_directives(action_id: str, result: Any) -> bool:
    """Persist the raw ``__movo_ui`` / ``__movo_ui_extra`` of a tool result."""
    raw = _extract_raw_directives(result)
    if not action_id or raw is None:
        return False
    try:
        collection = get_db()[COLLECTION]
        now = datetime.now(timezone.utc)
        await collection.replace_one(
            {"_id": str(action_id)},
            {
                "_id": str(action_id),
                "raw": raw,
                "created_at": now,
                "expires_at": now + timedelta(seconds=TTL_SECONDS),
            },
            upsert=True,
        )
        await _ensure_index(collection)
        return True
    except Exception:  # noqa: BLE001 - a stash failure must never fail the tool
        logger.warning("movo.ui failed to stash raw tool directives", exc_info=True)
        return False


async def load_tool_directives(action_id: str) -> dict[str, Any] | None:
    """Return the stashed raw directives for a kernel tool call id, if any."""
    if not action_id:
        return None
    try:
        doc = await get_db()[COLLECTION].find_one({"_id": str(action_id)})
    except Exception:  # noqa: BLE001
        logger.warning("movo.ui failed to load stashed tool directives", exc_info=True)
        return None
    raw = doc.get("raw") if isinstance(doc, dict) else None
    return raw if isinstance(raw, dict) else None


__all__ = ["stash_tool_directives", "load_tool_directives"]
