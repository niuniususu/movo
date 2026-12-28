"""Build a bounded profile and a semantic directory without duplicating history."""
import hashlib
import json
from uuid import uuid4


def identity(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def line(item):
    return item.get("headline") or item["content"]


def summary(state):
    items = state.get("items") or []
    if items:
        return "\n".join(line(x) for x in items)
    # Legacy rows stored a plain summary before structured items existed.
    legacy = state.get("summary")
    return legacy if isinstance(legacy, str) else ""


def profile(state):
    remaining = 2400
    result = []
    for item in state.get("items", []):
        if not item.get("uncertain") and item.get("core", item.get("general", True)) and len(line(item)) <= remaining:
            result.append(line(item))
            remaining -= len(line(item))
    return result


def revise(items, text):
    # Removed or rewritten lines also lose their old evidence. Never rehydrate
    # them from a stale index after a user correction.
    old = {line(item): item for item in items or []}
    lines = dict.fromkeys(x.strip() for x in text.splitlines() if x.strip())
    return [old.get(x) or dict(id=uuid4().hex, content=x, core=True, source="manual") for x in lines]


def leaves(items):
    return [leaf for item in items for leaf in item.get("sources") or [item]]


def directory(items):
    return [[i, line(x)[:180], x.get("kind"), x.get("source"), x.get("updated"),
             "unresolved" if x.get("uncertain") else x.get("action", "active")] for i, x in enumerate(items)]


def selected(items, indices):
    if not isinstance(indices, list):
        return []
    return [items[i] for i in dict.fromkeys(n for n in indices if type(n) is int and 0 <= n < len(items))][:5]
