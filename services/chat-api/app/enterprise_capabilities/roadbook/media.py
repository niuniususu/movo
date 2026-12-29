"""Asynchronous illustration fill for roadbook artifacts.

The roadbook HTML is returned immediately with loading placeholders.  A background
task fills up to a few slots: AI illustration first, open-web image search as the
fallback, then appends a new artifact version when the base version is unchanged.

Contract highlights (kept in sync with roadbook/service.py):
    IMAGE_KINDS, select_image_slots, search_image_candidates, download_image,
    store_web_image, generate_ai_image, start_fill, fill_roadbook_images
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import html
import json
import logging
import mimetypes
import re
import time
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from app.core.db import get_db
from app.enterprise_capabilities.roadbook import templates as roadbook_templates
from app.movo_ui import artifact_docs
from app.movo_ui.protocol import UiContext
from app.services.image_generation import generate_image_asset
from app.utils.oss_uploader import AliyunOSSUploader

logger = logging.getLogger(__name__)

# Image slots are filled for these itinerary item kinds, in this round-robin order.
IMAGE_KINDS = ("spot", "food", "stay", "show")
_KIND_ORDER = IMAGE_KINDS

# Signed URLs in the HTML must outlive the chat: 90 days (the uploader default is 1h).
LONG_TTL = 60 * 60 * 24 * 90

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_HTML_CHARS = 250_000
_ARTIFACTS = "movo_artifacts"

_MAX_CONCURRENT_SLOTS = 3
_SLOT_TIMEOUT = 140.0
_ARTIFACT_LOOKUP_WAIT = 20.0
_ARTIFACT_LOOKUP_INTERVAL = 0.4

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_BASE_HEADERS = {
    "User-Agent": _UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
}
_BING_M_RE = re.compile(r'\bm="([^"]+)"')
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_QUERY_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-z0-9]+")

_ALLOWED_IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
_KIND_LABELS = {"spot": "景点", "food": "美食", "stay": "住宿/酒店", "show": "演出/表演"}

# Strong references to background fill tasks (the event loop only keeps weak refs).
_FILL_TASKS: set[asyncio.Task[Any]] = set()


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text and (text.isdigit() or (text[0] in "+-" and text[1:].isdigit())):
            try:
                return int(text)
            except ValueError:
                return default
    return default


def _http_url(value: Any) -> str:
    """Return a trimmed http(s) URL, or '' for anything else (data:, //, javascript:...)."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > 2048 or any(ch.isspace() for ch in text):
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return text


def _first_http(*values: Any) -> str:
    for value in values:
        url = _http_url(value)
        if url:
            return url
    return ""


def _origin(url: str) -> str:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/"
    return ""


def _clean_text(value: Any, max_len: int = 120) -> str:
    if value is None:
        return ""
    text = str(value)
    text = html.unescape(text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _SPACE_RE.sub(" ", text).strip()
    return text[:max_len]


def _page_from_replace_url(value: Any) -> str:
    """Baidu acjson stores the source page URL(s) in replaceUrl (list or repr string)."""
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                url = _first_http(item.get("ObjURL"), item.get("ObjUrl"), item.get("objURL"))
                if url:
                    return url
    elif isinstance(value, str):
        for match in re.finditer(r"(?i)objurl['\"]?\s*:\s*['\"]([^'\"]+)['\"]", value):
            url = _http_url(html.unescape(match.group(1)))
            if url:
                return url
    return ""


# ---------------------------------------------------------------------------
# 1. Slot selection
# ---------------------------------------------------------------------------


def select_image_slots(data: dict, limit: int = 6) -> list[dict]:
    """Pick up to `limit` itinerary items for illustration, round-robin by kind.

    Slot ids mirror templates._normalize: `d{day}-i{raw_item_index}`, where the
    index is the 0-based position of the item in the original day's items list.
    The returned order is (day, index); bucket selection rotates through
    spot -> food -> stay -> show so one trip does not fill every slot with spots.
    """
    try:
        cap = int(limit)
    except (TypeError, ValueError):
        return []
    if cap <= 0 or not isinstance(data, dict):
        return []
    days = data.get("tripDays")
    if not isinstance(days, list):
        return []

    buckets: dict[str, list[dict]] = {kind: [] for kind in _KIND_ORDER}
    seen_slots: set[str] = set()
    for day_pos, day_entry in enumerate(days):
        if not isinstance(day_entry, dict):
            continue
        day_no = _as_int(day_entry.get("day"), 0)
        if day_no <= 0:
            day_no = day_pos + 1
        city = str(day_entry.get("city") or "").strip()
        items = day_entry.get("items")
        if not isinstance(items, list):
            continue
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").strip().lower()
            if kind not in IMAGE_KINDS:
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            slot = f"d{day_no}-i{idx}"
            if slot in seen_slots:
                continue
            seen_slots.add(slot)
            raw_query = item.get("imageQuery")
            if not isinstance(raw_query, str) or not raw_query.strip():
                raw_query = item.get("image_query")
            query = raw_query.strip() if isinstance(raw_query, str) and raw_query.strip() else ""
            if not query:
                query = f"{title} {city}".strip()
            buckets[kind].append({
                "slot": slot,
                "title": title,
                "kind": kind,
                "city": city,
                "day": day_no,
                "detail": str(item.get("detail") or "").strip(),
                "query": query,
                "_order": (day_no, idx),
            })

    for kind in _KIND_ORDER:
        buckets[kind].sort(key=lambda entry: entry["_order"])

    selected: list[dict] = []
    while len(selected) < cap:
        progressed = False
        for kind in _KIND_ORDER:
            if len(selected) >= cap:
                break
            if buckets[kind]:
                selected.append(buckets[kind].pop(0))
                progressed = True
        if not progressed:
            break

    selected.sort(key=lambda entry: entry["_order"])
    for entry in selected:
        entry.pop("_order", None)
    return selected


# ---------------------------------------------------------------------------
# 2. Open-web image search (Bing -> Baidu -> 360)
# ---------------------------------------------------------------------------


async def _bing_candidates(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    resp = await client.get(
        "https://www.bing.com/images/search",
        params={"q": query, "form": "HDRSC2", "first": 1},
    )
    if resp.status_code != 200:
        return []
    out: list[dict] = []
    for raw in _BING_M_RE.findall(resp.text or ""):
        try:
            data = json.loads(html.unescape(raw))
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        image_url = _first_http(data.get("murl"), data.get("turl"))
        if not image_url:
            continue
        out.append({
            "imageUrl": image_url,
            "pageUrl": _http_url(data.get("purl")),
            "title": _clean_text(data.get("t"), 120),
            "source": "bing",
        })
        if len(out) >= limit:
            break
    return out


async def _baidu_candidates(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    rn = max(8, min(30, limit * 2))
    resp = await client.get(
        "https://image.baidu.com/search/acjson",
        params={"tn": "resultjson_com", "ipn": "rj", "word": query, "pn": 0, "rn": rn},
        headers={"Referer": "https://image.baidu.com/"},
    )
    if resp.status_code != 200:
        return []
    try:
        payload = resp.json()
    except Exception:
        try:
            payload = json.loads(resp.text or "{}")
        except Exception:
            return []
    data = payload.get("data") if isinstance(payload, dict) else None
    out: list[dict] = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        image_url = _first_http(
            item.get("hoverURL"), item.get("middleURL"), item.get("thumbURL"),
            item.get("thumbUrl"), item.get("imgurl"),
        )
        if not image_url:
            continue
        page_url = _first_http(item.get("fromPageUrl"), item.get("fromURL"), item.get("pageUrl"))
        if not page_url:
            page_url = _page_from_replace_url(item.get("replaceUrl"))
        if not page_url:
            host = str(item.get("fromURLHost") or "").strip()
            if host and "." in host and " " not in host and "/" not in host:
                page_url = f"https://{host}"
        title = _clean_text(
            item.get("fromPageTitleEnc") or item.get("fromPageTitle") or item.get("title") or "", 120
        )
        out.append({"imageUrl": image_url, "pageUrl": page_url, "title": title, "source": "baidu"})
        if len(out) >= limit:
            break
    return out


async def _so_candidates(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    pn = max(8, min(30, limit * 2))
    resp = await client.get(
        "https://image.so.com/j",
        params={"q": query, "sn": 0, "pn": pn},
        headers={"Referer": "https://image.so.com/"},
    )
    if resp.status_code != 200:
        return []
    try:
        payload = resp.json()
    except Exception:
        return []
    items = payload.get("list") if isinstance(payload, dict) else None
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        image_url = _first_http(item.get("img"), item.get("imgurl"), item.get("thumb"), item.get("thumbUrl"))
        if not image_url:
            continue
        page_url = _first_http(item.get("link"), item.get("fromurl"), item.get("pageUrl"))
        title = _clean_text(item.get("title") or item.get("picTitle") or item.get("name") or "", 120)
        out.append({"imageUrl": image_url, "pageUrl": page_url, "title": title, "source": "so"})
        if len(out) >= limit:
            break
    return out


async def search_image_candidates(query: str, *, limit: int = 6, timeout: float = 8.0) -> list[dict]:
    """Search Bing images, then Baidu, then 360 until `limit` http(s) results are found.

    Never raises: a broken/blocked source is skipped and whatever was collected so far
    is returned. Each result is {imageUrl, pageUrl, title, source}.
    """
    collected: list[dict] = []
    cap = 0
    try:
        q = _SPACE_RE.sub(" ", str(query or "")).strip()
        cap = int(limit)
        if not q or cap <= 0:
            return []
        try:
            source_timeout = max(0.5, float(timeout))
        except (TypeError, ValueError):
            source_timeout = 8.0
        seen: set[str] = set()
        # Each source is asked for a wider pool than `limit`: stock/watermark
        # hosts and dead links are common in the first few hits, so the pool is
        # ranked (non-stock + title relevance) before picking `limit` results.
        raw_limit = min(40, max(cap * 4, 24))
        async with httpx.AsyncClient(
            timeout=source_timeout, trust_env=False, follow_redirects=True, headers=dict(_BASE_HEADERS)
        ) as client:
            sources = (
                ("bing", _bing_candidates),
                ("baidu", _baidu_candidates),
                ("so", _so_candidates),
            )
            for name, fetcher in sources:
                remaining = cap - len(collected)
                if remaining <= 0:
                    break
                try:
                    found = await asyncio.wait_for(
                        fetcher(client, q, raw_limit), timeout=source_timeout + 1.0
                    )
                except Exception as exc:  # noqa: BLE001 - a source failure must not break search
                    logger.info("roadbook image search source %s failed: %s", name, str(exc)[:160])
                    continue
                for cand in _rank_candidates(list(found or []), q):
                    image_url = _http_url(cand.get("imageUrl"))
                    if not image_url or image_url in seen:
                        continue
                    seen.add(image_url)
                    collected.append({
                        "imageUrl": image_url,
                        "pageUrl": _http_url(cand.get("pageUrl")),
                        "title": _clean_text(cand.get("title"), 120),
                        "source": str(cand.get("source") or name),
                    })
                    if len(collected) >= cap:
                        break
        return collected[:cap]
    except Exception as exc:  # noqa: BLE001 - search must never raise
        logger.warning("roadbook image search failed: %s", str(exc)[:200])
        return collected[:cap] if cap > 0 else []


# Stock/watermark photo sites tend to hotlink-block and/or stamp their images;
# they stay eligible but are tried after ordinary editorial/travel photos.
_STOCK_HOST_HINTS = (
    "699pic.com", "58pic.com", "nipic.com", "huitu.com", "veer.com", "redocn.com",
    "zcool.com", "16pic.com", "51miz.com", "qiantu.com", "zhitu.com", "sucai.com",
    "photophoto.cn", "stock.tuchong.com", "shutterstock", "dreamstime", "123rf",
    "alamy", "gettyimages", "istockphoto", "depositphotos", "adobestock",
)


def _query_terms(query: str) -> list[str]:
    """Meaningful terms of a query, in order (CJK runs and ASCII words)."""
    terms: list[str] = []
    for part in re.split(r"[\s,，、;；|/]+", str(query or "").lower()):
        for token in _QUERY_TOKEN_RE.findall(part):
            if token and token not in terms:
                terms.append(token)
    return terms


def _term_matches(term: str, haystack: str) -> bool:
    if not term or not haystack:
        return False
    if term in haystack:
        return True
    if len(term) >= 4 and re.match(r"^[\u4e00-\u9fff]+$", term):
        # "丽江古城夜景" still matches a title that only says "丽江古城"."""
        return any(term[pos:pos + 4] in haystack for pos in range(0, len(term) - 3))
    return False


def _candidate_relevance(cand: dict, query: str) -> int:
    """Score a candidate against the query; -1 when the subject term is absent.

    Relevance is a preference, not a hard gate: the search engine's own ranking
    is still trusted when no title echoes the query (the contract asks for
    "first try open-web search, AI only when that fails").  Queries without
    terms score 0 and keep their original order.
    """
    terms = _query_terms(query)
    if not terms:
        return 0
    haystack = " ".join([
        str(cand.get("title") or ""),
        unquote(str(cand.get("pageUrl") or "")),
    ]).lower()
    if not haystack.strip() or not _term_matches(terms[0], haystack):
        return -1
    score = 0
    for term in terms:
        if _term_matches(term, haystack):
            score += 10 + len(term)
    return score


def _host_penalty(cand: dict) -> int:
    host = (urlsplit(_http_url(cand.get("imageUrl"))).hostname or "").lower()
    return 1 if any(hint in host for hint in _STOCK_HOST_HINTS) else 0


def _rank_candidates(candidates: list[dict], query: str) -> list[dict]:
    """Stable relevance sort: non-stock candidates first, then query-echoing ones."""
    if not candidates:
        return []
    if not _query_terms(query):
        return list(candidates)
    return sorted(
        candidates,
        key=lambda item: (-_host_penalty(item), _candidate_relevance(item, query)),
        reverse=True,
    )


# ---------------------------------------------------------------------------
# 3. Download + storage
# ---------------------------------------------------------------------------


def _detect_image_type(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


async def download_image(url: str, *, referer: str = "", timeout: float = 12.0) -> tuple[bytes, str] | None:
    """Download one direct image URL (<= 8MB); JPEG/PNG/WebP/GIF only.

    Validates both the Content-Type header and the magic bytes; returns
    `(bytes, canonical_content_type)` or None on any failure.
    """
    try:
        target = _http_url(url)
        if not target:
            return None
        try:
            budget = max(0.5, float(timeout))
        except (TypeError, ValueError):
            budget = 12.0
        headers = {
            "User-Agent": _UA,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        }
        ref = _http_url(referer)
        if ref:
            headers["Referer"] = ref
        deadline = time.monotonic() + budget
        chunks: list[bytes] = []
        total = 0
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(budget), trust_env=False, follow_redirects=True, headers=headers
        ) as client:
            async with client.stream("GET", target) as resp:
                if resp.status_code != 200:
                    return None
                content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                if content_type == "image/jpg":
                    content_type = "image/jpeg"
                if content_type not in _ALLOWED_IMAGE_TYPES:
                    return None
                declared = str(resp.headers.get("content-length") or "").strip()
                if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                    return None
                async for chunk in resp.aiter_bytes():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        return None
                    chunks.append(chunk)
                    if time.monotonic() > deadline:
                        return None
        data = b"".join(chunks)
        if not data:
            return None
        detected = _detect_image_type(data)
        if not detected:
            return None
        return data, detected
    except Exception as exc:  # noqa: BLE001 - a bad candidate is skipped, never raised
        logger.info("roadbook image download failed: %s", str(exc)[:160])
        return None


async def _store_candidate(cand: dict, *, user_id: str, query: str) -> dict | None:
    """Download one candidate and persist it; returns the web image record or None."""
    if not isinstance(cand, dict):
        return None
    image_url = _http_url(cand.get("imageUrl"))
    if not image_url:
        return None
    page_url = _http_url(cand.get("pageUrl"))
    referer = page_url or _origin(image_url)
    downloaded = await download_image(image_url, referer=referer)
    if not downloaded:
        return None
    content, content_type = downloaded
    digest = hashlib.sha1(content).hexdigest()[:10]
    ext = _ALLOWED_IMAGE_TYPES.get(content_type, "jpg")
    file_name = f"roadbook_{digest}.{ext}"
    uploader = AliyunOSSUploader()
    _uploaded_url, object_path = uploader.upload_bytes_with_path(
        content, str(user_id or ""), file_name, content_type=content_type
    )
    if not object_path:
        return None
    signed_url = uploader.sign_url(object_path, expires=LONG_TTL)
    if not signed_url:
        return None
    return {
        "url": signed_url,
        "objectPath": object_path,
        "source": "web",
        "credit": "网络检索配图 · 仅供参考",
        "pageUrl": page_url or "",
        "title": _clean_text(cand.get("title"), 120),
        "query": str(query or ""),
    }


async def store_web_image(cand: dict | None, *, user_id: str, query: str) -> dict | None:
    """Store a web image for a slot: try `cand` first (when given), else search.

    When searching, at most `limit=6` candidates are fetched for `query`, ranked by
    title relevance to the query, and at most two are downloaded/stored in order;
    the first success is returned. Never raises; failures return None.
    """
    try:
        tried: set[str] = set()
        if isinstance(cand, dict):
            first_url = _http_url(cand.get("imageUrl"))
            if first_url:
                tried.add(first_url)
                try:
                    stored = await _store_candidate(cand, user_id=user_id, query=query)
                except Exception as exc:  # noqa: BLE001 - try the next candidate
                    logger.warning("roadbook web image store failed: %s", str(exc)[:200])
                    stored = None
                if stored:
                    return stored
        candidates = await search_image_candidates(query, limit=6)
        attempts = 0
        for item in _rank_candidates(candidates, query):
            image_url = _http_url(item.get("imageUrl"))
            if not image_url or image_url in tried:
                continue
            if attempts >= 2:
                break
            attempts += 1
            tried.add(image_url)
            try:
                stored = await _store_candidate(item, user_id=user_id, query=query)
            except Exception as exc:  # noqa: BLE001 - try the next candidate
                logger.warning("roadbook web image store failed: %s", str(exc)[:200])
                stored = None
            if stored:
                return stored
        return None
    except Exception as exc:  # noqa: BLE001 - web fill is best effort
        logger.warning("roadbook web image failed for %r: %s", str(query)[:60], str(exc)[:200])
        return None


# ---------------------------------------------------------------------------
# 4. AI fallback
# ---------------------------------------------------------------------------


def _build_ai_prompt(slot: dict, destination: str) -> str:
    kind = str(slot.get("kind") or "").strip().lower()
    label = _KIND_LABELS.get(kind, "旅行体验")
    title = str(slot.get("title") or "").strip()[:100] or "旅行目的地"
    city = str(slot.get("city") or "").strip()[:60] or str(destination or "").strip()[:60] or "旅行目的地"
    detail = _SPACE_RE.sub(" ", str(slot.get("detail") or "")).strip()[:160]
    parts = [
        f"为一份中文旅行路书创作一张配图，主题类别：{label}。",
        f"标题：{title}；地点：{city}。",
    ]
    if detail:
        parts.append(f"内容线索：{detail}。")
    if kind == "stay":
        parts.append("画面主体：酒店/民宿空间，舒适整洁的客房、床品、窗景或庭院，营造安心入住的旅行氛围。")
    elif kind == "food":
        parts.append("画面主体：当地特色美食，食物与餐桌布置为视觉中心，色泽诱人、有地方风味。")
    elif kind == "show":
        parts.append("画面主体：当地特色演出/表演现场，舞台灯光、服饰与现场氛围，富有感染力。")
    else:
        parts.append("画面主体：目的地的代表性景点风光与人文气息，有身临其境的旅行现场感。")
    parts.append(
        "画面要求：真实摄影感或精致旅行插画，光影自然、色彩和谐、构图干净；"
        "无文字、无水印、无拼贴，不要分屏、不要边框、不要logo，只输出一张完整的单幅画面。"
    )
    return "".join(parts)


async def generate_ai_image(slot: dict, destination: str, *, main_id: str, user_id: str) -> dict | None:
    """Generate a 1024x1024 illustration for one slot via the configured image model."""
    try:
        slot = slot if isinstance(slot, dict) else {}
        prompt = _build_ai_prompt(slot, destination)
        generated = await generate_image_asset(
            prompt=prompt,
            user_id=user_id,
            output_spec={"main_id": main_id},
            file_prefix="roadbook_image",
            size="1024x1024",
        )
        if not isinstance(generated, dict):
            logger.warning("roadbook ai image: empty result for slot %s", slot.get("slot"))
            return None
        uploader = AliyunOSSUploader()
        object_path = str(generated.get("object_path") or "").strip()
        if not object_path:
            object_path = uploader.object_path_from_url(str(generated.get("image_url") or ""))
        if not object_path:
            logger.warning("roadbook ai image: missing object_path for slot %s", slot.get("slot"))
            return None
        signed_url = uploader.sign_url(object_path, expires=LONG_TTL)
        if not signed_url:
            logger.warning("roadbook ai image: signing failed for slot %s", slot.get("slot"))
            return None
        return {
            "url": signed_url,
            "objectPath": object_path,
            "source": "ai",
            "credit": "AI 生成示意 · 非实景照片",
        }
    except Exception as exc:  # noqa: BLE001 - AI is a best-effort fallback
        logger.warning("roadbook ai image failed for slot %s: %s", str(slot.get("slot")), str(exc)[:200])
        return None


# ---------------------------------------------------------------------------
# 5. Background orchestration
# ---------------------------------------------------------------------------


def _on_fill_done(task: asyncio.Task[Any]) -> None:
    _FILL_TASKS.discard(task)
    if task.cancelled():
        return
    try:
        exc = task.exception()
    except Exception:  # noqa: BLE001
        return
    if exc is not None:
        logger.warning("roadbook media background task error: %s", str(exc)[:200])


def start_fill(**kwargs) -> asyncio.Task | None:
    """Schedule fill_roadbook_images in the background; returns None when nothing to do."""
    try:
        data = kwargs.get("data")
        limit = kwargs.get("limit", 6)
        if not isinstance(data, dict) or not select_image_slots(data, limit):
            return None
        task = asyncio.create_task(fill_roadbook_images(**kwargs))
    except Exception as exc:  # noqa: BLE001 - scheduling is optional, never block the roadbook
        logger.warning("roadbook media start_fill failed: %s", str(exc)[:200])
        return None
    _FILL_TASKS.add(task)
    task.add_done_callback(_on_fill_done)
    return task


async def _wait_for_artifact(
    db: Any, *, main_id: str, user_id: str, session_id: str, title: str, base_version: Any
) -> str:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _ARTIFACT_LOOKUP_WAIT
    clean_title = str(title or "").strip()[:200] or "未命名文档"
    query = {
        "main_id": str(main_id or ""),
        "user_id": str(user_id or ""),
        "session_id": str(session_id or ""),
        "title": clean_title,
        "current_version": base_version,
    }
    while True:
        doc = None
        try:
            doc = await db[_ARTIFACTS].find_one(query, sort=[("created_at", -1)])
        except Exception as exc:  # noqa: BLE001 - keep polling until the deadline
            logger.warning("roadbook media artifact lookup failed: %s", str(exc)[:160])
        if isinstance(doc, dict) and doc.get("_id"):
            return str(doc["_id"])
        remaining = deadline - loop.time()
        if remaining <= 0:
            return ""
        await asyncio.sleep(min(_ARTIFACT_LOOKUP_INTERVAL, remaining))


async def _register_fill_asset(
    media: dict[str, Any], *, slot: dict[str, Any], main_id: Any, user_id: Any,
    session_id: Any, destination: str, art_id: str, base: int | None, title: Any,
) -> dict[str, Any]:
    """Adopt a downloaded/generated illustration into AssetHub; never fatal."""
    object_path = str(media.get("objectPath") or "").strip()
    if not object_path:
        return {}
    filename = object_path.replace("\\", "/").rsplit("/", 1)[-1]
    mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
    try:
        from app.assets import hub as asset_hub

        asset, version_doc, _created = await asset_hub.ensure_asset(
            external_key=f"object:{object_path}", main_id=str(main_id or ""),
            role="derived", kind="image", title=f"{destination or title or '路书'} · {slot.get('title') or '配图'}",
            object_key=object_path, mime=mime, filename=filename, user_id=str(user_id or ""),
            session_id=str(session_id or ""), agent_key="roadbook.generate", author="agent",
            summary=f"路书配图 · {slot.get('title') or ''} · {media.get('source') or ''}",
            producer={"type": "capability", "name": "roadbook.generate", "source": str(media.get("source") or "")},
            source_asset_id=str(art_id or ""), source_version=base if base is not None else None,
            relation="illustration_for" if art_id else "", visible=False,
        )
        return {
            "assetId": str(asset.get("_id") or ""),
            "assetVersion": int(version_doc.get("version") or 1),
        }
    except Exception as exc:  # noqa: BLE001 - illustration remains usable without the ledger
        logger.warning("roadbook media: asset registration failed for %s: %s", object_path, str(exc)[:200])
        return {}


async def fill_roadbook_images(
    *,
    main_id,
    user_id,
    session_id,
    title,
    template_id,
    data,
    base_version,
    artifact_id=None,
    message_id=None,
    tool_call_id=None,
    limit=6,
    overall_timeout=300.0,
    task_block_id=None,
    agent_key="",
    agent_version=None,
) -> None:
    """Fill roadbook image slots in the background and append an artifact version.

    For each selected slot: AI illustration first (the user-facing default), then
    open-web image search as fallback. Progress is mirrored onto the request's
    `task` block so the card shows x/y while images are filling. Completed images
    are rendered into a copy of `data` (images map + mediaDone=True) and appended
    only when the artifact is still at `base_version`.
    """
    _progress_cb = None
    try:
        slots = select_image_slots(data, limit)
        if not slots:
            return
        total = len(slots)
        progress_lock = asyncio.Lock()
        from . import progress as roadbook_progress

        def _task_sections(media_status: str, media_note: str = "") -> list[dict[str, Any]]:
            return [
                {"id": "geo", "title": "真实路线与里程", "status": "done"},
                {"id": "render", "title": "渲染路书模板", "status": "done"},
                {
                    "id": "media", "title": "AI 插画配图", "status": media_status,
                    **({"note": media_note} if media_note else {}),
                },
                {"id": "finish", "title": "整理产出物", "status": "done"},
            ]

        async def _progress(
            state: str, percent: int, stage: str, detail: str,
            media_status: str, media_note: str = "",
        ) -> None:
            if not task_block_id:
                return
            async with progress_lock:
                try:
                    block = roadbook_progress.build_task_block(
                        str(task_block_id), title=str(title or ""), state=state,
                        percent=percent, stage=stage, detail=detail,
                        sections=_task_sections(media_status, media_note),
                    )
                    await roadbook_progress.write_task_block(
                        block,
                        main_id=str(main_id or ""),
                        user_id=str(user_id or ""),
                        conversation_id=str(session_id or ""),
                        message_id=str(message_id or ""),
                        tool_call_id=str(tool_call_id or ""),
                        agent_key=str(agent_key or ""),
                        agent_version=(agent_version if isinstance(agent_version, int) and not isinstance(agent_version, bool) else None),
                    )
                except Exception as exc:  # noqa: BLE001 - progress must not break filling
                    logger.warning("roadbook media progress write failed: %s", str(exc)[:200])

        _progress_cb = _progress
        await _progress(
            "running", 65, "media",
            f"路书已生成，正在补齐配图（0/{total} 张）…", "running", f"0/{total} 张",
        )

        db = get_db()
        art_id = str(artifact_id or "").strip()
        try:
            base = int(base_version)
        except (TypeError, ValueError):
            base = None
        if not art_id:
            art_id = await _wait_for_artifact(
                db, main_id=main_id, user_id=user_id, session_id=session_id,
                title=title, base_version=base if base is not None else base_version,
            )
            if not art_id:
                logger.info("roadbook media: artifact not found within %.0fs (title=%r); skip",
                            _ARTIFACT_LOOKUP_WAIT, str(title)[:80])
                await _progress(
                    "failed", 100, "media", "未找到路书产出物，配图未写入。", "failed", "未写入",
                )
                return

        try:
            total_budget = max(0.5, float(overall_timeout))
        except (TypeError, ValueError):
            total_budget = 300.0
        loop = asyncio.get_running_loop()
        reserve = min(5.0, total_budget * 0.1)
        work_deadline = loop.time() + max(0.1, total_budget - reserve)
        destination = str(data.get("destination") or "").strip() if isinstance(data, dict) else ""
        images: dict[str, dict] = {}
        semaphore = asyncio.Semaphore(_MAX_CONCURRENT_SLOTS)

        async def _fill_one(slot: dict) -> None:
            async with semaphore:
                remaining = work_deadline - loop.time()
                if remaining <= 0.05:
                    return
                budget = min(_SLOT_TIMEOUT, remaining)

                async def _obtain() -> dict | None:
                    # AI illustration is the default; keep part of the slot budget
                    # for the web-search fallback when the image model is unavailable.
                    try:
                        ai = await asyncio.wait_for(
                            generate_ai_image(slot, destination, main_id=str(main_id or ""), user_id=user_id),
                            timeout=max(5.0, budget * 0.65),
                        )
                    except asyncio.TimeoutError:
                        ai = None
                    if isinstance(ai, dict) and ai.get("url"):
                        return ai
                    return await store_web_image(None, user_id=user_id, query=slot["query"])

                media: Any = None
                try:
                    media = await asyncio.wait_for(_obtain(), timeout=budget)
                except asyncio.TimeoutError:
                    logger.info("roadbook media: slot %s timed out after %.1fs", slot["slot"], budget)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - one slot must not break the rest
                    logger.warning("roadbook media: slot %s failed: %s", slot["slot"], str(exc)[:200])
                if not isinstance(media, dict) or not media.get("url"):
                    return
                entry: dict[str, Any] = {
                    "url": str(media.get("url") or ""),
                    "alt": slot["title"],
                    "credit": str(media.get("credit") or ""),
                    "source": str(media.get("source") or ""),
                }
                page_url = _http_url(media.get("pageUrl"))
                if page_url:
                    entry["pageUrl"] = page_url
                entry.update(await _register_fill_asset(
                    media, slot=slot, main_id=main_id, user_id=user_id, session_id=session_id,
                    destination=destination, art_id=art_id, base=base, title=title,
                ))
                images[slot["slot"]] = entry
                done = len(images)
                await _progress(
                    "running", min(95, 65 + int(30 * done / max(1, total))), "media",
                    f"正在补齐配图（{done}/{total} 张）…", "running", f"{done}/{total} 张",
                )

        tasks = [asyncio.create_task(_fill_one(slot)) for slot in slots]
        try:
            remaining = max(0.0, work_deadline - loop.time())
            await asyncio.wait(tasks, timeout=remaining)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, asyncio.CancelledError):
                    continue
                if isinstance(result, Exception):
                    logger.warning("roadbook media slot task failed: %s", str(result)[:200])

        logger.info("roadbook media: filled %d/%d slots for %r", len(images), len(slots), str(title)[:80])

        new_data = copy.deepcopy(data)
        new_data["images"] = images
        new_data["mediaDone"] = True
        try:
            new_html = roadbook_templates.render_roadbook(template_id, new_data)
        except Exception as exc:  # noqa: BLE001 - render failure keeps the original artifact
            logger.warning("roadbook media: render failed: %s", str(exc)[:200])
            await _progress(
                "failed", 100, "media", "配图回填后的路书渲染失败，配图未写入。", "failed", "未写入",
            )
            return
        if not isinstance(new_html, str) or not new_html.strip():
            logger.warning("roadbook media: render returned empty html")
            await _progress(
                "failed", 100, "media", "配图回填后的路书渲染为空，配图未写入。", "failed", "未写入",
            )
            return
        if len(new_html) > MAX_HTML_CHARS:
            logger.warning("roadbook media: rendered html too large (%d chars); skip", len(new_html))
            await _progress(
                "failed", 100, "media", "配图回填后的路书超出大小限制，配图未写入。", "failed", "未写入",
            )
            return

        # Never overwrite a user's edit (or any other newer version).
        fresh = await db[_ARTIFACTS].find_one({"_id": art_id})
        if not isinstance(fresh, dict):
            logger.info("roadbook media: artifact %s not found before append; skip", art_id)
            await _progress(
                "failed", 100, "media", "路书产出物已不存在，配图未写入。", "failed", "未写入",
            )
            return
        try:
            current_version = int(fresh.get("current_version"))
        except (TypeError, ValueError):
            current_version = None
        if base is None or current_version is None or current_version != base:
            logger.info(
                "roadbook media: artifact %s version changed (current=%s base=%s); skip to protect edits",
                art_id, fresh.get("current_version"), base_version,
            )
            await _progress(
                "failed", 100, "media", "路书版本已更新，为保护编辑未写入配图。", "failed", "未写入",
            )
            return

        ui_ctx = UiContext(
            main_id=str(main_id or ""),
            user_id=str(user_id or ""),
            session_id=str(session_id or ""),
            message_id=str(message_id) if message_id else None,
            tool_call_id=str(tool_call_id) if tool_call_id else None,
            tool_name="roadbook_generate",
        )
        summary = f"补充配图（{len(images)}/{len(slots)} 张）"
        try:
            _artifact, version = await artifact_docs.create_or_update_artifact(
                ui_ctx,
                title=title,
                kind="html",
                html=new_html,
                summary=summary,
                artifact_id=art_id,
            )
        except artifact_docs.ArtifactError as exc:
            logger.warning("roadbook media: artifact append rejected (%s): %s",
                           getattr(exc, "code", ""), str(exc)[:200])
            await _progress(
                "failed", 100, "media", "配图版本写入被拒绝，路书保持原样。", "failed", "未写入",
            )
            return
        except Exception as exc:  # noqa: BLE001 - background task must not crash the caller
            logger.warning("roadbook media: artifact append failed: %s", str(exc)[:200])
            await _progress(
                "failed", 100, "media", "配图版本写入失败，路书保持原样。", "failed", "未写入",
            )
            return
        logger.info(
            "roadbook media: appended version %s to artifact %s (%d/%d images)",
            (version or {}).get("version"), art_id, len(images), len(slots),
        )
        filled = len(images)
        final_state = "done" if filled >= total else ("partial" if filled else "failed")
        final_note = f"{filled}/{total} 张"
        await _progress(
            final_state, 100, "done",
            (f"路书已生成，已补齐配图（{filled}/{total} 张）。" if filled
             else "路书已生成；配图未成功，保留占位。"),
            ("done" if filled else "failed"), final_note,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - background task logs and exits quietly
        logger.exception("roadbook media: fill failed: %s", str(exc)[:300])
        if _progress_cb is not None:
            try:
                await _progress_cb(
                    "failed", 100, "media", "配图补齐异常，路书本身不受影响。", "failed", "未完成",
                )
            except Exception:  # noqa: BLE001 - already on the failure path
                pass


__all__ = [
    "IMAGE_KINDS",
    "LONG_TTL",
    "select_image_slots",
    "search_image_candidates",
    "download_image",
    "store_web_image",
    "generate_ai_image",
    "start_fill",
    "fill_roadbook_images",
]
