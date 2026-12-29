"""Read-side access to published business sub-agent profiles (chat runtime)."""
from __future__ import annotations

import json
import re
from typing import Any

from app.core.db import get_db

AGENTS = "business_agents"
VERSIONS = "business_agent_versions"


async def load_published_agent(tenant_id: str, key: str) -> dict[str, Any] | None:
    """Return the pinned published snapshot of a business agent, or None.

    The snapshot is the immutable unit a conversation runs against: editing the
    draft afterwards never changes what an already-started conversation uses
    until the next turn re-resolves the current published version.
    """
    key = str(key or "").strip()
    if not key:
        return None
    db = get_db()
    doc = await db[AGENTS].find_one({"main_id": tenant_id, "key": key})
    if doc is None or doc.get("status") != "active":
        return None
    version = int(doc.get("published_version") or 0)
    if version < 1:
        return None
    row = await db[VERSIONS].find_one(
        {"main_id": tenant_id, "agent_id": doc["_id"], "version": version}
    )
    if row is None:
        return None
    snapshot = dict(row.get("snapshot") or {})
    snapshot["key"] = str(doc.get("key") or key)
    snapshot["agent_id"] = str(doc["_id"])
    snapshot["published_version"] = version
    return snapshot


async def bind_conversation_agent(tenant_id: str, conversation_id: str, agent: dict[str, Any], *, chain: list[str] | None = None) -> None:
    """Record which business agent owns a conversation (used by chaining + UI)."""
    from datetime import datetime, timezone

    db = get_db()
    now = datetime.now(timezone.utc)
    await db["business_agent_sessions"].update_one(
        {"main_id": tenant_id, "conversation_id": conversation_id},
        {"$set": {
            "main_id": tenant_id,
            "conversation_id": conversation_id,
            "agent_key": str(agent.get("key") or ""),
            "agent_id": str(agent.get("agent_id") or ""),
            "agent_version": int(agent.get("published_version") or 0),
            "chain": list(chain or [str(agent.get("key") or "")]),
            "updated_at": now,
        }, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


async def conversation_agent(tenant_id: str, conversation_id: str) -> dict[str, Any] | None:
    return await get_db()["business_agent_sessions"].find_one(
        {"main_id": tenant_id, "conversation_id": conversation_id}
    )


# ---------------------------------------------------------------------------
# Default chat (no agent selected) → business agent auto-handoff
# ---------------------------------------------------------------------------

#: Legacy fallback keyword routes. New agents carry their own routing contract
#: in ``entry.routing`` (compiled from the business pack) and are discovered
#: dynamically; these two built-ins keep older published snapshots routable
#: until they are re-applied/re-published with routing metadata.
INTENT_ROUTES: tuple[dict[str, Any], ...] = (
    {
        "agentKey": "travel-roadbook",
        "packId": "travel-roadbook",
        "keywords": (
            "路书", "行程规划", "行程单", "行程安排", "旅行计划", "旅游计划",
            "旅行攻略", "旅游攻略", "出行计划", "出行方案", "自驾游", "自由行",
        ),
    },
    {
        "agentKey": "image-designer",
        "packId": "image-design",
        "keywords": ("海报", "封面", "配图", "宣传图", "主视觉", "视觉设计"),
    },
)

#: User messages produced by MOVO standard-block submissions (drawer confirm,
#: choice submit, artifact comment …). They continue the flow that owns the
#: submitted block.
CONTINUATION_MARKERS: tuple[str, ...] = ("[块提交]", "[交互页提交]", "[路书批注]", "[组件操作]", "[A2UI action]")

_ROUTE_STOP_BIGRAMS = frozenset({
    "帮我", "我做", "一张", "一个", "一份", "可以", "请帮", "给我", "生成",
    "根据", "按照", "什么", "怎么", "这个", "那个", "一下", "我的", "想要", "需要",
    "请你", "我想", "进行", "并且", "然后", "直接", "现在", "能否", "是不",
})


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "").lower())


def _bigrams(text: str) -> set[str]:
    value = _normalize(text)
    return {
        value[index:index + 2]
        for index in range(max(0, len(value) - 1))
        if value[index:index + 2] not in _ROUTE_STOP_BIGRAMS
        and not all(ch in "，。,.!?！？、:：;；\"'“”‘’（）()【】[]{}<>《》" for ch in value[index:index + 2])
    }


def routing_metadata(agent: dict[str, Any]) -> dict[str, Any]:
    """Public routing/presentation contract stored on a published agent entry."""
    entry = agent.get("entry") if isinstance(agent.get("entry"), dict) else {}
    routing = entry.get("routing") if isinstance(entry.get("routing"), dict) else {}
    keywords: list[str] = []
    for raw in routing.get("keywords") or []:
        text = str(raw or "").strip()
        if text and text not in keywords:
            keywords.append(text)
    capabilities = [
        dict(item) for item in (entry.get("capabilities") or [])
        if isinstance(item, dict) and str(item.get("prompt") or "").strip()
    ]
    examples = [str(item).strip() for item in (entry.get("examples") or []) if str(item or "").strip()]
    return {
        "enabled": bool(routing.get("enabled")),
        "keywords": keywords,
        "capabilities": capabilities,
        "examples": examples,
    }


def _intent_documents(agent: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    # Only descriptive text participates in fuzzy bigram matching. Bare routing
    # keywords are matched by substring in _candidate_score; putting a short
    # keyword such as "做一张图" in this list made its 1 shared bigram ("做一")
    # score 0.5 against "帮我做一个表格…" and hijacked generic chat.
    documents = [str(agent.get("name") or ""), str(agent.get("description") or "")]
    for item in meta["capabilities"]:
        documents.extend([str(item.get("title") or ""), str(item.get("description") or ""), str(item.get("prompt") or "")])
    documents.extend(meta["examples"])
    pack = (agent.get("entry") or {}).get("businessPack") if isinstance(agent.get("entry"), dict) else {}
    if isinstance(pack, dict):
        for stage in pack.get("stages") or []:
            if isinstance(stage, dict):
                documents.extend([str(stage.get("title") or ""), str(stage.get("role") or "")])
    return [text for text in documents if text.strip()]


def _candidate_score(text: str, agent: dict[str, Any], meta: dict[str, Any]) -> tuple[tuple[float, int, int], bool]:
    normalized = _normalize(text)
    text_bigrams = _bigrams(text)
    hit_positions: list[int] = []
    for keyword in meta["keywords"]:
        needle = _normalize(keyword)
        if needle:
            position = normalized.find(needle)
            if position >= 0:
                hit_positions.append(position)
    name = _normalize(str(agent.get("name") or ""))
    name_hit = bool(name) and name in normalized
    best_overlap = 0.0
    best_shared = 0
    if text_bigrams:
        for document in meta["documents"]:
            doc_bigrams = _bigrams(document)
            if not doc_bigrams:
                continue
            shared = len(text_bigrams & doc_bigrams)
            overlap = shared / max(1, min(len(text_bigrams), len(doc_bigrams)))
            if overlap > best_overlap:
                best_overlap = overlap
                best_shared = shared
    # Strong signal: any configured keyword hit, the agent name, or a message
    # that is genuinely close to a public capability/example prompt. Fuzzy
    # overlap needs a long message and several shared bigrams: a single shared
    # bigram with a short phrase must never switch the conversation's agent.
    score = len(hit_positions) * 20.0 + best_overlap * 40.0 + (12.0 if name_hit else 0.0)
    latest_hit = max(hit_positions) if hit_positions else -1
    strong_similarity = len(text_bigrams) >= 6 and best_shared >= 4 and best_overlap >= 0.6
    qualifies = bool(hit_positions) or name_hit or strong_similarity
    return (score, len(hit_positions), latest_hit), qualifies


async def routing_candidates(tenant_id: str) -> list[dict[str, Any]]:
    """All active published agents that opted into default-chat auto routing."""
    db = get_db()
    rows = await db[AGENTS].find({
        "main_id": tenant_id,
        "status": "active",
        "published_version": {"$gte": 1},
    }).sort("updated_at", -1).to_list(length=200)
    candidates: list[dict[str, Any]] = []
    for row in rows:
        agent = await load_published_agent(tenant_id, str(row.get("key") or ""))
        if not agent:
            continue
        meta = routing_metadata(agent)
        if not meta["enabled"]:
            continue
        meta["documents"] = _intent_documents(agent, meta)
        candidates.append({"agent": agent, "meta": meta})
    return candidates


def pick_routing_candidate(candidates: list[dict[str, Any]], text: str) -> dict[str, Any] | None:
    best_agent: dict[str, Any] | None = None
    best_score: tuple[float, int, int] | None = None
    for candidate in candidates:
        score, qualifies = _candidate_score(text, candidate["agent"], candidate["meta"])
        if not qualifies or score[0] <= 0:
            continue
        if best_score is None or score > best_score:
            best_score = score
            best_agent = candidate["agent"]
    return best_agent


def _block_id_from_text(text: str) -> str:
    # Single parser (app.movo_ui.card_actions): prose may itself mention
    # "[块提交]", so every marker is scanned for the first JSON with a blockId.
    from app.movo_ui.card_actions import block_id_from_text

    return block_id_from_text(text)


async def _continuation_agent(tenant_id: str, conversation_id: str | None, text: str) -> dict[str, Any] | None:
    """Route a standard-block submission back to the agent that owns the block."""
    if not conversation_id:
        return None
    # One parser for new [块提交] messages AND the legacy [A2UI action] /
    # [组件操作] formats (one-version read compatibility).
    from app.movo_ui.card_actions import resolve_block_id

    block_id = await resolve_block_id(tenant_id, conversation_id, text)
    if not block_id:
        return None
    try:
        block = await get_db()["movo_ui_blocks"].find_one({
            "_id": block_id,
            "main_id": tenant_id,
            "conversationId": conversation_id,
        })
    except Exception:  # noqa: BLE001 - routing must never break the turn
        return None
    key = str((block or {}).get("agent_key") or "").strip() if isinstance(block, dict) else ""
    if not key:
        # Blocks created before the current turn carried the active agent have
        # an empty agent_key. Recognise the stable block-id families of the
        # built-in flows so submissions still reach their owner after a switch.
        legacy_key = ""
        if block_id.startswith(("roadbook_", "itinerary_plan_")):
            legacy_key = "travel-roadbook"
        elif block_id.startswith("image_design_"):
            legacy_key = "image-designer"
        key = legacy_key
    if not key:
        return None
    return await load_published_agent(tenant_id, key)


def detect_business_intent(text: str) -> dict[str, Any] | None:
    """Return the matching intent route for a default-chat user message.

    A message often mentions the previous result before asking for something
    else ("路书做得不错，再帮我做一张海报").  So the route is chosen by weight,
    not by first keyword: more keyword hits win, and on a tie the route whose
    keyword was mentioned *latest* wins.
    """
    value = str(text or "").strip()
    if not value:
        return None
    best_route: dict[str, Any] | None = None
    best_score: tuple[int, int] | None = None
    for route in INTENT_ROUTES:
        hits: list[int] = []
        for keyword in route["keywords"]:
            start = 0
            while True:
                index = value.find(keyword, start)
                if index < 0:
                    break
                hits.append(index)
                start = index + len(keyword)
        if not hits:
            continue
        score = (len(hits), max(hits))
        if best_score is None or score > best_score:
            best_route = route
            best_score = score
    return best_route


def is_pack_continuation(text: str) -> bool:
    value = str(text or "")
    return any(marker in value for marker in CONTINUATION_MARKERS)


async def _find_active_agent(tenant_id: str, *, agent_key: str = "", pack_id: str = "") -> dict[str, Any] | None:
    db = get_db()
    base = {"main_id": tenant_id, "status": "active", "published_version": {"$gte": 1}}
    doc = None
    if agent_key:
        doc = await db[AGENTS].find_one({**base, "key": agent_key})
    if doc is None and pack_id:
        rows = await db[AGENTS].find({**base, "entry.businessPack.packId": pack_id}).sort("updated_at", -1).to_list(length=5)
        doc = rows[0] if rows else None
    if doc is None:
        return None
    return await load_published_agent(tenant_id, str(doc.get("key") or ""))


async def auto_route_agent(tenant_id: str, conversation_id: str | None, text: str) -> dict[str, Any] | None:
    """Pick a business sub-agent for a default-chat turn, or None for generic chat.

    Decision order:

    1. A standard-block submission (``[块提交]``) goes back to the agent that
       produced the block, even after the conversation switched to another agent.
    2. A message matching a routing-enabled published agent (keywords, name,
       capabilities or examples configured in admin) switches to that agent.
    3. Otherwise an already-bound conversation keeps its current agent, so
       natural follow-ups like "第 2 天改轻松一点" / "再来一张" stay in the flow
       that owns the pending confirmation/artifact.
    4. A fresh conversation without a business intent stays with the generic
       assistant.
    """
    if conversation_id and is_pack_continuation(text):
        owner = await _continuation_agent(tenant_id, conversation_id, text)
        if owner is not None:
            return owner
    candidates = await routing_candidates(tenant_id)
    picked: dict[str, Any] | None = None
    if candidates:
        picked = pick_routing_candidate(candidates, text)
    else:
        # Backward compatibility for tenants that have not re-published a pack
        # agent since routing metadata was introduced.
        route = detect_business_intent(text)
        if route is not None:
            picked = await _find_active_agent(
                tenant_id, agent_key=str(route["agentKey"]), pack_id=str(route["packId"]),
            )
    if picked is not None:
        return picked
    if conversation_id:
        binding = await conversation_agent(tenant_id, conversation_id)
        key = str((binding or {}).get("agent_key") or "").strip()
        if key:
            return await load_published_agent(tenant_id, key)
    return None
