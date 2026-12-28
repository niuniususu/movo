"""Shape personal memory entries and their sources for the owner-facing view."""
from datetime import datetime, timezone

from .digest import leaves

KINDS = ("identity", "preference", "self_assessment", "constraint", "decision", "experience", "goal")
PROVENANCE_FIELDS = ("session", "at", "quote", "episode", "outcome")


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _kind(value):
    return value if value in KINDS else None


def _time(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        try:
            return datetime.fromtimestamp(value, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value:
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return value
    return None


def _stamp(value):
    parsed = _time(value)
    if not parsed:
        return None
    return datetime.fromisoformat(parsed.replace("Z", "+00:00"))


def status(item):
    if not isinstance(item, dict):
        return "active"
    if item.get("uncertain"):
        return "unresolved"
    if item.get("action") == "provisional":
        return "provisional"
    return "active"


def _support(item):
    value = item.get("support")
    return value if type(value) is int and value >= 0 else 0


def _origin(item):
    value = item.get("source")
    return value if value in ("automatic", "manual", "legacy") else "unknown"


def _has_provenance(item):
    if any(item.get(key) not in (None, "", []) for key in PROVENANCE_FIELDS):
        return True
    return _kind(item.get("kind")) is not None


def source_view(item, titles):
    """Describe one source leaf. Missing attribution stays null, never invented."""
    session = _text(item.get("session")) or None
    return {
        "session_id": session,
        "title": titles.get(session) if session else None,
        "time": _time(item.get("at")) or _time(item.get("updated")),
        "kind": _kind(item.get("kind")),
        "status": status(item),
        "support": _support(item),
        "confirmed": _support(item) >= 2 or item.get("action") == "confirm",
        "outcome": _text(item.get("outcome")) or None,
        "quote": _text(item.get("quote")) or None,
        "episode": _text(item.get("episode")),
    }


def item_view(item, titles):
    """Describe one editable memory entry and all of its source leaves."""
    if not isinstance(item, dict):
        return None
    content = _text(item.get("content"))
    headline = _text(item.get("headline"))
    display = headline or content
    if not display:
        return None
    content = content or display
    nested = item.get("sources")
    members = [row for row in nested if isinstance(row, dict)] if isinstance(nested, list) else []
    if members:
        sources = [source_view(row, titles) for row in members]
    elif _has_provenance(item):
        sources = [source_view(item, titles)]
    else:
        # Manual and legacy rows never had a conversation to point at.
        sources = []
    own_kind = _kind(item.get("kind"))
    if own_kind is None and sources:
        kinds = {row["kind"] for row in sources}
        if len(kinds) == 1:
            own_kind = next(iter(kinds))
    overall = status(item)
    if overall == "active" and members:
        states = {row["status"] for row in sources}
        overall = "unresolved" if "unresolved" in states else (
            "provisional" if "provisional" in states else "active")
    support = _support(item)
    if not support:
        support = sum(row["support"] for row in sources)
    updated = _time(item.get("updated"))
    if updated is None and sources:
        stamps = [(stamp, row["time"]) for row in sources if (stamp := _stamp(row["time"]))]
        if stamps:
            updated = max(stamps, key=lambda pair: pair[0])[1]
    return {
        "id": _text(item.get("id")),
        "headline": display,
        "content": content,
        "kind": own_kind,
        "origin": _origin(item),
        "status": overall,
        "support": support,
        "confirmed": support >= 2 or item.get("action") == "confirm",
        "core": bool(item.get("core")),
        "edited": bool(item.get("edited")),
        "episode": _text(item.get("episode")),
        "updated": updated,
        "sources": sources,
    }


def build(items, titles=None):
    views = (item_view(item, titles or {}) for item in items or [])
    return [row for row in views if row]


def source_sessions(items):
    """Return valid session ids mentioned by any memory leaf."""
    found = set()
    for leaf in leaves([item for item in items or [] if isinstance(item, dict)]):
        if isinstance(leaf, dict) and isinstance(leaf.get("session"), str):
            found.add(leaf["session"])
    return found
