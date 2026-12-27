"""Original, self-contained HTML templates for MOVO editable roadbooks.

Three visual directions are provided: a hand-drawn journal (rb-journal), a bold
route-map guide (rb-route) and a film-magazine layout (rb-film).  Every render
returns one complete HTML document that only uses inline CSS / inline SVG and
system fonts: no scripts, remote images, web fonts or stylesheet links.

Public API:
    ROADBOOK_TEMPLATES: list[dict]
    render_roadbook(template_id: str, data: dict) -> str
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote

ROADBOOK_TEMPLATES: list[dict] = [
    {
        "id": "rb-journal",
        "name": "手账拼贴",
        "mood": "奶油黄 · 贴纸 · 手绘路线",
        "description": "奶油纸感底纹配胶带、拍立得与手绘虚线路线，把每一天写成一本旅行手账。",
        "previewUrl": "/roadbook-templates/rb-journal.svg",
        "recommended": True,
        "palette": "cream paper #fbf4e6, coral #d9714f, ink green #2f5d50, butter #ffd9a8",
    },
    {
        "id": "rb-route",
        "name": "路线图攻略",
        "mood": "大标题 · 路线轴 · 避坑贴士",
        "description": "亮色渐变封面与荧光笔大标题，一张路线图串起全程，避坑贴士一眼可见。",
        "previewUrl": "/roadbook-templates/rb-route.svg",
        "recommended": False,
        "palette": "white base, xiaohongshu red #ff2442, tangerine #ff8a3d, butter #ffd166, teal #16a3a8",
    },
    {
        "id": "rb-film",
        "name": "胶片杂志",
        "mood": "莫兰迪 · 拍立得 · 杂志排版",
        "description": "森林绿与米白的杂志版式，衬线标题、胶片齿孔相框与细线分栏，像一册慢旅行特辑。",
        "previewUrl": "/roadbook-templates/rb-film.svg",
        "recommended": False,
        "palette": "ivory #f2ede2, forest green #203a30, sage #7e8f7c, ochre #b08a55, dusty rose #b47b6b",
    },
]

_TEMPLATE_IDS = ("rb-journal", "rb-route", "rb-film")
_TEMPLATE_NAMES = {"rb-journal": "手账拼贴", "rb-route": "路线图攻略", "rb-film": "胶片杂志"}
_DEFAULT_DISCLAIMER = "行程为规划建议，票价、开放时间、班次与天气以官方最新公告为准；页面插画为示意，非实景照片。"
_ILLUSTRATION_NOTE = "图为主视觉插画 · 非实景照片"

_KINDS: dict[str, tuple[str, str]] = {
    "traffic": ("🚌", "交通"),
    "spot": ("📍", "景点"),
    "food": ("🍜", "美食"),
    "stay": ("🏨", "住宿"),
    "tip": ("💡", "贴士"),
    "other": ("✦", "行程"),
}

_MODE_ICONS = (
    ("高铁", "🚄"), ("动车", "🚄"), ("火车", "🚆"), ("飞机", "✈️"), ("航班", "✈️"),
    ("自驾", "🚗"), ("租车", "🚗"), ("包车", "🚐"), ("大巴", "🚌"), ("公交", "🚌"),
    ("地铁", "🚇"), ("步行", "🚶"), ("轮渡", "⛴️"), ("游船", "⛴️"),
)

# ---------------------------------------------------------------------------
# Small value helpers (all data text goes through _esc before it reaches HTML)
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    """Coerce a user supplied value to a trimmed string ('' for empty)."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "、".join(part for part in (_text(v) for v in value) if part)
    return ""


def _clip(value: Any, limit: int) -> str:
    s = _text(value)
    if limit > 0 and len(s) > limit:
        return s[: max(1, limit - 1)].rstrip() + "…"
    return s


def _esc(value: Any) -> str:
    return html.escape(_text(value), quote=True)


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(float(str(value).strip().split()[0]))
    except (TypeError, ValueError, IndexError):
        return default


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        parts: list[Any] = re.split(r"[\n,，、;；/|]+", value)
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        return []
    out: list[str] = []
    for part in parts:
        if isinstance(part, (dict, list, tuple)) or isinstance(part, bool):
            continue
        t = _text(part)
        if t and t not in out:
            out.append(t)
    return out


def _safe_url(value: Any) -> str:
    """Only http(s) URLs are allowed to become links."""
    url = _text(value)
    if not url or not re.match(r"^https?://[^\s]+$", url, re.IGNORECASE):
        return ""
    return url


def _amap_url(keyword: Any) -> str:
    kw = _text(keyword)
    if not kw:
        return ""
    return "https://uri.amap.com/search?keyword=" + quote(kw, safe="")


def _mode_icon(mode: str) -> str:
    for key, icon in _MODE_ICONS:
        if key in mode:
            return icon
    return "🧭"


def _day_span(numbers: list[int]) -> str:
    nums = sorted({n for n in numbers if isinstance(n, int) and n > 0})
    if not nums:
        return ""
    if len(nums) == 1:
        return f"D{nums[0]}"
    if nums == list(range(nums[0], nums[-1] + 1)):
        return f"D{nums[0]}-D{nums[-1]}"
    return "·".join(f"D{n}" for n in nums[:4])


def _date_label(raw: dict) -> str:
    """Human date for a day: prefer dateLabel, then format an ISO date."""
    label = _text(raw.get("dateLabel"))
    if label:
        return label
    date_raw = _text(raw.get("date"))
    if not date_raw:
        return ""
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", date_raw)
    if m:
        return f"{int(m.group(2))} 月 {int(m.group(3))} 日"
    return date_raw


def _iso_date(raw: dict) -> str:
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", _text(raw.get("date")))
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def _route_nodes(data: dict, trip_days: list[dict]) -> list[dict]:
    """Route stops for the SVG map: explicit route first, then deduped cities."""
    nodes: list[dict] = []
    for item in _as_list(data.get("route")):
        if isinstance(item, dict):
            name = _text(item.get("name") or item.get("city") or item.get("title"))
            if name:
                nodes.append({"name": name, "days": _text(item.get("days")), "note": _text(item.get("note"))})
        elif isinstance(item, str) and item.strip():
            nodes.append({"name": item.strip(), "days": "", "note": ""})
        if len(nodes) >= 8:
            break

    day_map: dict[str, list[int]] = {}
    for idx, day in enumerate(trip_days):
        city = day["city"]
        if not city:
            continue
        day_map.setdefault(city, []).append(day["day"] if day["day"] > 0 else idx + 1)

    if not nodes:
        for city, nums in day_map.items():
            nodes.append({"name": city, "days": _day_span(nums), "note": ""})

    for node in nodes:
        if not node["days"] and node["name"] in day_map:
            node["days"] = _day_span(day_map[node["name"]])

    if not nodes:
        fallback = _text(data.get("destination")) or "目的地"
        nodes.append({"name": fallback, "days": "全程", "note": "把想去的地方，一站一站串起来"})
    return nodes[:8]


def _prepare(data: Any) -> dict:
    data = data if isinstance(data, dict) else {}

    trip_days: list[dict] = []
    first_iso = last_iso = ""
    for idx, raw in enumerate(_as_list(data.get("tripDays"))):
        if not isinstance(raw, dict):
            continue
        iso = _iso_date(raw)
        if iso:
            first_iso = first_iso or iso
            last_iso = iso
        day_no = _int(raw.get("day"), idx + 1) or idx + 1
        if day_no <= 0:
            day_no = idx + 1
        items: list[dict] = []
        for it in _as_list(raw.get("items")):
            if isinstance(it, dict):
                title = _text(it.get("title"))
                detail = _text(it.get("detail"))
                if not title and detail:
                    title = _clip(detail, 36)
                if not title:
                    continue
                kind = _text(it.get("kind")).lower()
                if kind not in _KINDS:
                    kind = "other"
                items.append({"time": _text(it.get("time")), "title": title, "detail": detail, "kind": kind})
            elif isinstance(it, str) and it.strip():
                items.append({"time": "", "title": _clip(it, 80), "detail": "", "kind": "other"})
        trip_days.append({
            "day": day_no,
            "date": _date_label(raw),
            "city": _text(raw.get("city")),
            "theme": _text(raw.get("theme")),
            "items": items,
            "tip": _text(raw.get("tip")),
        })

    destination = _text(data.get("destination"))
    days_count = _int(data.get("days"), 0)
    if days_count <= 0:
        days_count = len(trip_days)
    title = _text(data.get("title")) or (f"{destination} 路书" if destination else "我的旅行路书")

    date_range = _text(data.get("dateRange"))
    if not date_range and first_iso and last_iso:
        date_range = first_iso if first_iso == last_iso else f"{first_iso} — {last_iso}"

    travelers = _text(data.get("travelers"))
    if travelers.isdigit():
        travelers = f"{travelers} 人"

    interests = [i.strip("# ").strip() for i in _str_list(data.get("interests"))[:8]]
    interests = [i for i in interests if i]
    tags: list[str] = []
    for t in _str_list(data.get("tags")):
        clean = _clip(t.strip().lstrip("#").strip(), 20)
        if clean and clean not in tags:
            tags.append(clean)
    if not tags:
        for cand in [destination, *interests, _text(data.get("budget")), _text(data.get("pace")), _text(data.get("transport"))]:
            if cand and cand not in tags:
                tags.append(cand)
    tags = tags[:8]

    practical_raw = data.get("practical") if isinstance(data.get("practical"), dict) else {}
    budget_rows: list[dict] = []
    for row in _as_list(practical_raw.get("budget"))[:24]:
        if isinstance(row, dict):
            item = _text(row.get("item") or row.get("label") or row.get("name"))
            note = _text(row.get("note") or row.get("detail"))
            amount = _text(row.get("amount") or row.get("value"))
            if item or note or amount:
                budget_rows.append({"item": item or "—", "note": note, "amount": amount or "—"})
        elif isinstance(row, str) and row.strip():
            budget_rows.append({"item": row.strip(), "note": "", "amount": "—"})
    practical = {
        "weather": _text(practical_raw.get("weather")),
        "packing": _str_list(practical_raw.get("packing"))[:24],
        "booking": _str_list(practical_raw.get("booking"))[:16],
        "tips": _str_list(practical_raw.get("tips"))[:16],
        "budgetNote": _text(practical_raw.get("budgetNote") or practical_raw.get("budget_note")),
        "budget": budget_rows,
    }

    navigation: list[dict] = []
    for raw in _as_list(data.get("navigation"))[:12]:
        if not isinstance(raw, dict):
            continue
        frm = _text(raw.get("from"))
        to = _text(raw.get("to"))
        if not frm and not to:
            continue
        navigation.append({
            "from": frm or "上一站",
            "to": to or "下一站",
            "mode": _text(raw.get("mode") or raw.get("transport")) or "城际交通",
            "duration": _text(raw.get("duration") or raw.get("time")),
            "distance": _text(raw.get("distance")),
            "tip": _text(raw.get("tip") or raw.get("note")),
        })

    sources: list[dict] = []
    for raw in _as_list(data.get("sources"))[:16]:
        if isinstance(raw, dict):
            st = _text(raw.get("title"))
            su = _safe_url(raw.get("url"))
            if st or su:
                sources.append({"title": st or su, "url": su})
        elif isinstance(raw, str) and raw.strip():
            sources.append({"title": raw.strip(), "url": ""})

    chips: list[dict] = []
    for icon, label, value in (
        ("👥", "同行", travelers),
        ("💰", "预算", _text(data.get("budget"))),
        ("⏱", "节奏", _text(data.get("pace"))),
        ("🚄", "交通", _text(data.get("transport"))),
    ):
        if value:
            chips.append({"icon": icon, "label": label, "value": value})

    return {
        "title": title,
        "destination": destination,
        "dateRange": date_range,
        "days": days_count,
        "days_label": (f"{days_count} 天 {days_count - 1} 晚" if days_count > 1 else (f"{days_count} 天" if days_count == 1 else "")),
        "travelers": travelers,
        "budget": _text(data.get("budget")),
        "pace": _text(data.get("pace")),
        "transport": _text(data.get("transport")),
        "interests": interests,
        "notes": _text(data.get("notes")),
        "tags": tags,
        "tripDays": trip_days,
        "route": _route_nodes(data, trip_days),
        "navigation": navigation,
        "practical": practical,
        "sources": sources,
        "chips": chips,
        "generatedAt": _text(data.get("generatedAt")),
        "disclaimer": _text(data.get("disclaimer")) or _DEFAULT_DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Inline route-map SVG (layout adapts to 1-8 stops, serpentine for 5-8)
# ---------------------------------------------------------------------------

_ROUTE_POINTS = {
    1: [(360, 150)],
    2: [(200, 160), (520, 160)],
    3: [(140, 196), (360, 112), (580, 196)],
    4: [(112, 196), (276, 96), (446, 196), (608, 96)],
}


def _route_layout(n: int) -> list[tuple[float, float]]:
    if n in _ROUTE_POINTS:
        return list(_ROUTE_POINTS[n])
    k = (n + 1) // 2
    m = n - k
    top = [100 + i * (444 / (k - 1)) for i in range(k)] if k > 1 else [360]
    bottom = [160 + i * (456 / (m - 1)) for i in range(m)] if m > 1 else [360]
    pts = [(round(x), 76) for x in top] + [(round(x), 250) for x in reversed(bottom)]
    return pts


def _route_svg(nodes: list[dict]) -> str:
    n = len(nodes)
    pts = _route_layout(n)
    k = (n + 1) // 2

    links: list[str] = []
    for i in range(n - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        if y1 == y2:
            if x2 > x1:
                d = f"M{x1 + 34} {y1} L{x2 - 42} {y2}"
            else:
                d = f"M{x1 - 34} {y1} L{x2 + 42} {y2}"
        elif n >= 5 and i == k - 1:
            # serpentine turn: sweep around the right margin so labels stay clear
            d = f"M{x1 + 34} {y1} C{x1 + 110} {y1} 668 {y2} {x2 + 42} {y2}"
        else:
            dx, dy = x2 - x1, y2 - y1
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            ux, uy = dx / length, dy / length
            d = (f"M{x1 + ux * 34:.1f} {y1 + uy * 34:.1f} "
                 f"L{x2 - ux * 42:.1f} {y2 - uy * 42:.1f}")
        links.append(f'<path class="rm-link" d="{d}"/>')

    node_parts: list[str] = []
    for i, (node, (cx, cy)) in enumerate(zip(nodes, pts)):
        name = _esc(_clip(node["name"], 5))
        days_text = _clip(node["days"] or "停留", 8)
        note = _clip(node["note"], 9)
        badge_w = 22 + sum(10 if ord(ch) < 128 else 17 for ch in days_text)
        bx = cx - badge_w / 2
        node_parts.append(
            f'<g class="rm-node rm-node--{i % 3}">'
            f'<circle class="rm-halo" cx="{cx}" cy="{cy}" r="36"/>'
            f'<circle class="rm-dot" cx="{cx}" cy="{cy}" r="28"/>'
            f'<text class="rm-num" x="{cx}" y="{cy + 8.5}" text-anchor="middle">{i + 1}</text>'
            f'<text class="rm-city" x="{cx}" y="{cy + 58}" text-anchor="middle">{name}</text>'
            f'<g class="rm-days"><rect class="rm-days-bg" x="{bx:.1f}" y="{cy + 68}" width="{badge_w:.1f}" height="24" rx="12"/>'
            f'<text class="rm-days-text" x="{cx}" y="{cy + 85}" text-anchor="middle">{_esc(days_text)}</text></g>'
            + (f'<text class="rm-note" x="{cx}" y="{cy + 112}" text-anchor="middle">{_esc(note)}</text>' if note else "")
            + '</g>'
        )

    names = " → ".join(_clip(node["name"], 12) for node in nodes)
    return (
        "<svg class='rb-route-map' viewBox=\"0 0 720 380\" role=\"img\" "
        "aria-labelledby=\"rb-map-title rb-map-desc\" xmlns=\"http://www.w3.org/2000/svg\">"
        f'<title id="rb-map-title">路线图：{_esc(names)}</title>'
        '<desc id="rb-map-desc">按行程顺序绘制的停留点与建议路线示意图，非等比例地图。</desc>'
        '<defs><marker id="rb-map-arrow" viewBox="0 0 12 12" refX="10" refY="6" '
        'markerWidth="12" markerHeight="12" markerUnits="userSpaceOnUse" orient="auto">'
        '<path class="rm-arrow" d="M1 1 L11 6 L1 11 Q3.4 6 1 1 Z"/></marker></defs>'
        f'<g class="rm-links">{"".join(links)}</g>'
        f'<g class="rm-nodes">{"".join(node_parts)}</g>'
        "</svg>"
    )


# ---------------------------------------------------------------------------
# Original inline SVG illustrations (hand drawn per template, no external art)
# ---------------------------------------------------------------------------


def _art_journal_lake() -> str:
    return (
        '<svg class="rb-art rb-art--lake" viewBox="0 0 400 280" role="img" '
        'aria-label="原创插画：苍山洱海日出与小帆船" xmlns="http://www.w3.org/2000/svg">'
        '<defs>'
        '<linearGradient id="rbj-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fdeacb"/><stop offset="1" stop-color="#f8cfa2"/></linearGradient>'
        '<linearGradient id="rbj-lake" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fd3ca"/><stop offset="1" stop-color="#5fa9a4"/></linearGradient>'
        '</defs>'
        '<rect width="400" height="280" fill="url(#rbj-sky)"/>'
        '<circle cx="298" cy="76" r="52" fill="#ffe7c4" opacity="0.75"/>'
        '<circle cx="298" cy="76" r="33" fill="#ffa066"/>'
        '<g fill="#fff8ea" opacity="0.82">'
        '<ellipse cx="82" cy="62" rx="36" ry="11"/><ellipse cx="108" cy="50" rx="24" ry="9"/><ellipse cx="60" cy="52" rx="18" ry="7"/>'
        '<ellipse cx="206" cy="38" rx="28" ry="8" opacity="0.7"/><ellipse cx="228" cy="30" rx="16" ry="6" opacity="0.7"/>'
        '</g>'
        '<path d="M0 172 L64 118 L110 148 L170 88 L232 156 L282 124 L334 160 L400 118 L400 200 L0 200 Z" fill="#93ad9b"/>'
        '<path d="M170 88 L184 104 L176 102 L170 112 L164 102 L156 104 Z" fill="#fff5e4"/>'
        '<path d="M64 118 L74 129 L68 128 L64 135 L60 128 L54 129 Z" fill="#fff5e4"/>'
        '<path d="M0 188 L56 150 L116 178 L188 130 L254 182 L318 152 L400 184 L400 212 L0 212 Z" fill="#5e8374"/>'
        '<path d="M188 130 L200 144 L193 142 L188 151 L183 142 L176 144 Z" fill="#f4ead6" opacity="0.9"/>'
        '<rect y="196" width="400" height="84" fill="url(#rbj-lake)"/>'
        '<path d="M0 196 H400" stroke="#f5fbf3" stroke-width="2" opacity="0.55"/>'
        '<g fill="none" stroke="#f4fbf4" stroke-linecap="round" opacity="0.55">'
        '<path d="M26 214 q14 -6 28 0 t28 0" stroke-width="2"/><path d="M270 222 q14 -6 28 0 t28 0" stroke-width="2"/>'
        '<path d="M64 240 q14 -6 28 0 t28 0" stroke-width="1.8"/><path d="M300 250 q12 -5 24 0 t24 0" stroke-width="1.8"/>'
        '</g>'
        '<ellipse cx="298" cy="210" rx="30" ry="5" fill="#ffd3a2" opacity="0.75"/>'
        '<path d="M298 214 q-8 16 -18 28 M298 214 q6 16 14 26 M298 214 q0 22 2 34" stroke="#ffd3a2" stroke-width="2.4" fill="none" opacity="0.6" stroke-linecap="round"/>'
        '<g>'
        '<path d="M146 226 Q174 242 214 224 L204 216 L158 216 Z" fill="#c65a40"/>'
        '<path d="M156 216 H206 L202 210 H160 Z" fill="#f6e4c4"/>'
        '<path d="M186 214 V158" stroke="#6d4632" stroke-width="3" stroke-linecap="round"/>'
        '<path d="M188 162 Q218 180 208 204 H188 Z" fill="#fff3dc"/>'
        '<path d="M184 170 Q168 184 170 204 H184 Z" fill="#f5d9ad"/>'
        '<path d="M160 232 q30 8 62 -4" stroke="#3e6f66" stroke-width="2" fill="none" opacity="0.5"/>'
        '</g>'
        '<g stroke="#416b57" stroke-linecap="round" fill="none">'
        '<path d="M24 280 Q34 250 22 222" stroke-width="3"/><path d="M38 280 Q52 252 46 226" stroke-width="2.4"/>'
        '<path d="M52 280 Q62 258 70 240" stroke-width="2.2"/>'
        '</g>'
        '<ellipse cx="22" cy="218" rx="4" ry="11" fill="#8a5a3c"/><ellipse cx="46" cy="222" rx="3.6" ry="9" fill="#8a5a3c"/>'
        '<g fill="none" stroke="#6b5b4c" stroke-width="1.8" stroke-linecap="round">'
        '<path d="M76 92 q7 -7 14 0 q7 -7 14 0"/><path d="M112 78 q5 -5 10 0 q5 -5 10 0"/>'
        '</g>'
        '</svg>'
    )


def _art_journal_town() -> str:
    return (
        '<svg class="rb-art rb-art--town" viewBox="0 0 240 190" role="img" '
        'aria-label="原创插画：古城屋檐与灯笼" xmlns="http://www.w3.org/2000/svg">'
        '<rect width="240" height="190" fill="#fbe4c2"/>'
        '<circle cx="196" cy="40" r="32" fill="#ffe6bf" opacity="0.6"/>'
        '<circle cx="196" cy="40" r="21" fill="#ffd28e"/>'
        '<g fill="#fff8ea" opacity="0.85">'
        '<ellipse cx="56" cy="38" rx="28" ry="9"/><ellipse cx="78" cy="29" rx="18" ry="7"/><ellipse cx="148" cy="46" rx="20" ry="6" opacity="0.7"/>'
        '</g>'
        '<path d="M0 92 L36 62 L70 84 L108 52 L150 86 L190 64 L240 88 V124 H0 Z" fill="#b3c4aa"/>'
        '<g>'
        '<rect x="14" y="116" width="58" height="50" fill="#f4e2c5"/>'
        '<path d="M4 120 L43 88 L82 120 Z" fill="#b85a43"/>'
        '<path d="M4 120 H82" stroke="#7f3f30" stroke-width="3"/>'
        '<rect x="30" y="128" width="20" height="22" fill="#7b5b45"/>'
        '<path d="M40 128 V150 M30 139 H50" stroke="#d8b48a" stroke-width="1.4"/>'
        '</g>'
        '<g>'
        '<rect x="88" y="106" width="76" height="60" fill="#f9ecd4"/>'
        '<path d="M76 112 L126 72 L176 112 Z" fill="#a94f3c"/>'
        '<path d="M76 112 H176" stroke="#743a2c" stroke-width="3.5"/>'
        '<rect x="100" y="122" width="18" height="20" fill="#8a6a4d"/>'
        '<path d="M109 122 V142 M100 132 H118" stroke="#e6cba6" stroke-width="1.4"/>'
        '<rect x="132" y="122" width="18" height="20" fill="#8a6a4d"/>'
        '<path d="M141 122 V142 M132 132 H150" stroke="#e6cba6" stroke-width="1.4"/>'
        '</g>'
        '<g>'
        '<rect x="176" y="130" width="54" height="46" fill="#f1dcbd"/>'
        '<path d="M166 134 L203 106 L240 134 Z" fill="#c2694d"/>'
        '<path d="M166 134 H240" stroke="#8a4a36" stroke-width="3"/>'
        '<rect x="194" y="142" width="16" height="18" fill="#8a6a4d"/>'
        '<path d="M202 142 V160 M194 151 H210" stroke="#e6cba6" stroke-width="1.4"/>'
        '</g>'
        '<path d="M82 118 Q130 132 180 114" stroke="#8a6a50" stroke-width="1.5" fill="none"/>'
        '<g fill="#ff8a5c"><circle cx="104" cy="124" r="6"/><circle cx="128" cy="128" r="6"/><circle cx="152" cy="124" r="6"/></g>'
        '<g stroke="#b8442f" stroke-width="1.4"><path d="M104 130 V136"/><path d="M128 134 V140"/><path d="M152 130 V136"/></g>'
        '<rect y="166" width="240" height="24" fill="#d8b88f"/>'
        '<path d="M0 172 H240" stroke="#c3a074" stroke-width="1.4" stroke-dasharray="6 6"/>'
        '</svg>'
    )


def _art_route_snow() -> str:
    return (
        '<svg class="rb-art rb-art--snow" viewBox="0 0 480 280" role="img" '
        'aria-label="原创插画：雪山下的古城与公路" xmlns="http://www.w3.org/2000/svg">'
        '<defs>'
        '<linearGradient id="rbr-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fe7e8"/><stop offset="0.62" stop-color="#e6f8e4"/><stop offset="1" stop-color="#fff3c7"/></linearGradient>'
        '</defs>'
        '<rect width="480" height="280" fill="url(#rbr-sky)"/>'
        '<circle cx="386" cy="58" r="52" fill="#fff1b8" opacity="0.5"/>'
        '<circle cx="386" cy="58" r="33" fill="#ffd166"/>'
        '<g fill="#ffffff" opacity="0.92">'
        '<ellipse cx="110" cy="58" rx="40" ry="13"/><ellipse cx="140" cy="46" rx="24" ry="10"/><ellipse cx="84" cy="46" rx="20" ry="9"/>'
        '<ellipse cx="284" cy="40" rx="26" ry="8" opacity="0.8"/><ellipse cx="302" cy="33" rx="15" ry="6" opacity="0.8"/>'
        '</g>'
        '<path d="M0 214 L70 120 L104 154 L196 48 L282 160 L336 104 L414 180 L480 128 L480 240 L0 240 Z" fill="#2b7a8f"/>'
        '<path d="M196 48 L282 160 L230 160 L208 108 Z" fill="#1f6478" opacity="0.85"/>'
        '<path d="M196 48 L222 78 L210 74 L202 88 L192 74 L180 80 Z" fill="#ffffff"/>'
        '<path d="M70 120 L84 137 L77 134 L70 145 L64 134 L56 137 Z" fill="#f6fbf7"/>'
        '<path d="M336 104 L352 122 L344 120 L336 132 L328 119 L320 122 Z" fill="#f6fbf7"/>'
        '<path d="M414 180 L430 195 L423 193 L416 203 L410 192 L403 195 Z" fill="#f6fbf7" opacity="0.9"/>'
        '<path d="M0 222 C60 196 120 206 180 226 C240 246 300 222 360 200 C410 182 450 192 480 204 V280 H0Z" fill="#16a3a8"/>'
        '<path d="M0 252 C70 230 150 240 230 256 C320 274 400 252 480 236 V280 H0Z" fill="#0d7c82"/>'
        '<g>'
        '<rect x="36" y="202" width="56" height="48" fill="#fff6e3"/>'
        '<path d="M24 206 L64 176 L104 206 Z" fill="#ff6b4a"/>'
        '<path d="M24 206 H104" stroke="#d94f33" stroke-width="3"/>'
        '<rect x="50" y="216" width="16" height="16" fill="#ffd166"/>'
        '<rect x="74" y="226" width="10" height="24" fill="#0e7c82"/>'
        '</g>'
        '<g>'
        '<rect x="100" y="188" width="72" height="62" fill="#fffaf0"/>'
        '<path d="M88 192 L136 156 L184 192 Z" fill="#e85a3c"/>'
        '<path d="M88 192 H184" stroke="#c6462c" stroke-width="3"/>'
        '<rect x="114" y="204" width="16" height="16" fill="#ffd166"/>'
        '<rect x="142" y="204" width="16" height="16" fill="#ffd166"/>'
        '<rect x="128" y="230" width="14" height="20" fill="#0e7c82"/>'
        '</g>'
        '<g>'
        '<rect x="180" y="210" width="50" height="42" fill="#fff3dd"/>'
        '<path d="M170 214 L205 186 L240 214 Z" fill="#ff8a3d"/>'
        '<path d="M170 214 H240" stroke="#e06a20" stroke-width="3"/>'
        '<rect x="192" y="222" width="12" height="12" fill="#ffd166"/>'
        '</g>'
        '<g>'
        '<rect x="256" y="236" width="4" height="18" fill="#5b4636"/>'
        '<circle cx="258" cy="226" r="14" fill="#0b6b5f"/><circle cx="246" cy="235" r="10" fill="#0b6b5f"/><circle cx="270" cy="235" r="10" fill="#0b6b5f"/>'
        '<rect x="300" y="242" width="3" height="14" fill="#5b4636"/><circle cx="302" cy="234" r="10" fill="#0f8577"/>'
        '</g>'
        '<path d="M0 280 C80 262 150 270 230 262 C320 252 400 262 480 250" stroke="#ffd166" stroke-width="13" fill="none" stroke-linecap="round"/>'
        '<path d="M0 280 C80 262 150 270 230 262 C320 252 400 262 480 250" stroke="#ffffff" stroke-width="2.4" fill="none" stroke-dasharray="9 11" opacity="0.9"/>'
        '</svg>'
    )


def _art_film_terrace() -> str:
    return (
        '<svg class="rb-art rb-art--terrace" viewBox="0 0 480 300" role="img" '
        'aria-label="原创插画：暮色中的梯田与远山" xmlns="http://www.w3.org/2000/svg">'
        '<defs>'
        '<linearGradient id="rbf-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d9c9ab"/><stop offset="0.55" stop-color="#c8b492"/><stop offset="1" stop-color="#b7a486"/></linearGradient>'
        '</defs>'
        '<rect width="480" height="300" fill="url(#rbf-sky)"/>'
        '<circle cx="338" cy="86" r="64" fill="#efe0bd" opacity="0.4"/>'
        '<circle cx="338" cy="86" r="38" fill="#e6d2a6"/>'
        '<g fill="#e3d4b8" opacity="0.5">'
        '<ellipse cx="110" cy="70" rx="58" ry="8"/><ellipse cx="180" cy="92" rx="40" ry="6"/><ellipse cx="392" cy="128" rx="52" ry="7"/>'
        '</g>'
        '<path d="M0 152 L66 108 L118 134 L194 88 L268 138 L338 110 L410 144 L480 114 V220 H0Z" fill="#7c8c78" opacity="0.85"/>'
        '<path d="M0 192 C80 152 160 178 240 198 C320 218 400 186 480 152 V300 H0Z" fill="#5e7764"/>'
        '<path d="M0 214 C80 180 170 202 250 222 C330 242 410 216 480 186 L480 222 C410 248 330 270 250 252 C170 234 80 216 0 242 Z" fill="#6f8770"/>'
        '<path d="M0 252 C90 226 170 250 250 268 C330 286 410 264 480 238 L480 272 C410 294 330 314 250 298 C170 282 90 264 0 284 Z" fill="#566f5c"/>'
        '<path d="M0 290 C90 270 170 292 250 306 C330 318 410 300 480 280 V300 H0Z" fill="#334f42"/>'
        '<g fill="none" stroke="#c8b68c" stroke-linecap="round">'
        '<path d="M0 228 C90 198 170 222 250 240 C330 258 410 234 480 206" stroke-width="2.2" opacity="0.45"/>'
        '<path d="M0 266 C90 242 170 264 250 282 C330 300 410 278 480 252" stroke-width="2" opacity="0.4"/>'
        '<path d="M0 250 C90 224 170 248 250 266 C330 284 410 262 480 236" stroke-width="1.4" opacity="0.3"/>'
        '</g>'
        '<g>'
        '<rect x="84" y="168" width="24" height="16" fill="#2d4438"/>'
        '<path d="M80 170 L96 156 L112 170 Z" fill="#3c5646"/>'
        '<rect x="94" y="174" width="4" height="5" fill="#d7c39a"/>'
        '<rect x="88" y="184" width="4" height="10" fill="#3c5646"/>'
        '</g>'
        '<g fill="#3c5646">'
        '<circle cx="404" cy="184" r="10"/><circle cx="420" cy="190" r="8"/><circle cx="388" cy="192" r="7"/>'
        '</g>'
        '<path d="M250 224 C228 242 300 252 270 272 C252 284 300 294 332 300" stroke="#d6c39a" stroke-width="3" fill="none" stroke-linecap="round" stroke-dasharray="1 8" opacity="0.6"/>'
        '<g fill="none" stroke="#4f5f50" stroke-width="1.8" stroke-linecap="round">'
        '<path d="M196 66 q6 -6 12 0 q6 -6 12 0"/><path d="M232 52 q4 -4 8 0 q4 -4 8 0"/>'
        '</g>'
        '</svg>'
    )


# ---------------------------------------------------------------------------
# Template 1 — 手账拼贴 (cream journal / scrapbook)
# ---------------------------------------------------------------------------

_JOURNAL_CSS = """
:root{--paper:#fbf4e6;--paper-2:#fffdf6;--ink:#33453a;--soft:#6f6253;--coral:#d9714f;--coral-deep:#b8553a;--green:#2f5d50;--butter:#ffd9a8;--line:#e6d3b2}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;color:var(--ink);font-family:"Microsoft YaHei","PingFang SC","Hiragino Sans GB","Noto Sans CJK SC",sans-serif;font-size:15px;line-height:1.75;background-color:#efe3cc;background-image:radial-gradient(rgba(155,120,78,.16) 1px,transparent 1.4px);background-size:22px 22px}
img,svg{max-width:100%}
a{color:inherit}
.rb-page{position:relative;max-width:900px;margin:0 auto;padding:36px 32px 24px;background-color:var(--paper);background-image:radial-gradient(rgba(190,150,100,.2) 1px,transparent 1.4px);background-size:18px 18px;box-shadow:0 0 0 1px rgba(160,120,70,.12),0 18px 50px rgba(90,60,30,.14);overflow:hidden}
.rb-art{display:block;width:100%;height:auto}
.rb-cover{position:relative;padding:26px 6px 4px;text-align:center}
.rb-washi{position:absolute;top:2px;left:-6px;width:130px;height:30px;background:repeating-linear-gradient(45deg,#f2b77f 0 8px,#ffe4c0 8px 16px);opacity:.95;transform:rotate(-5deg);clip-path:polygon(0 0,100% 0,97% 25%,100% 50%,97% 75%,100% 100%,0 100%,3% 75%,0 50%,3% 25%)}
.rb-eyebrow{margin:0 0 10px;font-size:11.5px;font-weight:700;letter-spacing:.22em;color:var(--coral-deep)}
.rb-title{margin:0 0 10px;font-family:'STKaiti','KaiTi','Kaiti SC','Microsoft YaHei',serif;font-size:44px;font-weight:700;line-height:1.24;letter-spacing:.01em;color:#2f4036;overflow-wrap:anywhere;text-wrap:balance}
.rb-date{margin:0 0 14px;font-size:13px;letter-spacing:.04em;color:#7d6b56}
.rb-chips{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin:0 0 4px;padding:0;list-style:none}
.rb-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 11px;border-radius:999px;background:#fff8ea;border:1px solid #e7d3b2;font-size:12px;color:#5f4d3b;box-shadow:0 2px 0 rgba(160,120,70,.1)}
.rb-chip span{color:#8a7761}
.rb-chip b{font-weight:700;color:#33453a}
.rb-polaroids{position:relative;display:flex;justify-content:center;padding:20px 0 36px;min-height:220px}
.rb-polaroid{margin:0;padding:10px 10px 8px;background:#fffefb;border-radius:3px;box-shadow:0 8px 18px rgba(96,70,40,.18),0 1px 2px rgba(96,70,40,.12)}
.rb-polaroid--a{position:relative;z-index:1;width:min(72%,380px);transform:rotate(-3deg)}
.rb-polaroid--a::before{content:"";position:absolute;z-index:2;top:-12px;left:50%;width:112px;height:26px;margin-left:-56px;background:repeating-linear-gradient(45deg,rgba(242,183,127,.94) 0 7px,rgba(255,228,192,.94) 7px 14px);transform:rotate(2deg);clip-path:polygon(0 0,100% 0,97% 30%,100% 60%,96% 100%,0 100%,3% 60%,0 30%)}
.rb-polaroid--b{position:absolute;z-index:2;right:8%;bottom:0;width:min(40%,206px);padding:8px 8px 6px;transform:rotate(5deg)}
.rb-polaroid .rb-art{border-radius:2px;background:#f8e8cc}
.rb-polaroid figcaption{padding:5px 2px 1px;font-size:10.5px;line-height:1.4;letter-spacing:.02em;color:#9a8874;text-align:center}
.rb-days-sticker{position:absolute;z-index:3;top:0;left:calc(50% - 160px);width:92px;height:92px;margin:0;display:flex;align-items:center;justify-content:center;border-radius:50%;border:2px dashed #fff3dd;background:#ffd9a8;color:#7a4326;font-family:'STKaiti','KaiTi',serif;font-size:18px;font-weight:700;line-height:1.35;text-align:center;transform:rotate(-10deg);box-shadow:0 3px 0 rgba(160,110,60,.25)}
.rb-tags{display:flex;flex-wrap:wrap;justify-content:center;gap:7px;margin:0 0 6px;padding:0;list-style:none}
.rb-tag{padding:2px 10px;border-radius:6px;background:#eaf1e4;color:#3f6253;font-size:12.5px;font-weight:700;letter-spacing:.02em}
.rb-tag:nth-child(even){background:#ffe9d2;color:#96512f;transform:rotate(1.2deg)}
.rb-interests{margin:0;font-size:12px;color:#8a7761;letter-spacing:.02em}
.rb-illus-note{display:none}
.rb-sec{margin-top:36px}
.rb-sec__head{display:flex;align-items:center;gap:10px;margin:0 0 3px}
.rb-sec__no{flex:none;display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:50%;background:var(--coral);color:#fff;font-family:'STKaiti','KaiTi',serif;font-size:15px;font-weight:700;transform:rotate(-6deg);box-shadow:0 2px 0 rgba(160,80,50,.25)}
.rb-sec h2{display:inline;margin:0;padding:0 4px 0 0;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:28px;font-weight:700;line-height:1.3;letter-spacing:.02em;color:var(--ink);background:linear-gradient(transparent 64%,rgba(255,217,168,.78) 64%)}
.rb-sec__sub{margin:2px 0 14px 44px;font-size:12.5px;letter-spacing:.03em;color:#8a7761}
.rb-map-card{position:relative;padding:14px 12px 10px;background:var(--paper-2);border:1.6px dashed #cbb28b;border-radius:20px;box-shadow:0 6px 0 rgba(190,150,100,.12)}
.rb-map-card::before{content:"";position:absolute;top:-11px;left:50%;width:96px;height:22px;margin-left:-48px;background:repeating-linear-gradient(45deg,#f2b77f 0 7px,#ffe4c0 7px 14px);opacity:.9;transform:rotate(-2deg);clip-path:polygon(0 0,100% 0,97% 30%,100% 60%,96% 100%,0 100%,3% 60%,0 30%)}
.rb-route-map{display:block;width:100%;max-width:720px;height:auto;margin:0 auto}
.rb-legend{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:4px 14px;margin-top:2px;font-size:12px;color:#7d6b56}
.rb-legend__dot{display:inline-block;width:11px;height:11px;margin-right:4px;border-radius:50%;border:2.5px solid var(--coral);background:#fff7e8;vertical-align:-1px}
.rb-legend__dash{display:inline-block;width:24px;margin-right:4px;border-top:2.5px dashed var(--coral);vertical-align:3px}
.rb-legend__note{font-size:11.5px;color:#a08d76}
.rb-route-map .rm-halo{fill:none;stroke:#e4c9a3;stroke-width:2;stroke-dasharray:3 6;stroke-linecap:round}
.rb-route-map .rm-dot{fill:#fff9ec;stroke:#d9714f;stroke-width:3}
.rb-route-map .rm-num{fill:#2f5d50;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:25px;font-weight:700}
.rb-route-map .rm-city{fill:#33453a;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:27px;font-weight:700}
.rb-route-map .rm-days-bg{fill:#ffd9a8;stroke:#f0be83;stroke-width:1}
.rb-route-map .rm-days-text{fill:#7a4326;font-family:"Microsoft YaHei",sans-serif;font-size:17px;font-weight:700}
.rb-route-map .rm-note{fill:#8d7a66;font-family:"Microsoft YaHei",sans-serif;font-size:19.5px}
.rb-route-map .rm-link{fill:none;stroke:#d9714f;stroke-width:3;stroke-linecap:round;stroke-dasharray:1 9;marker-end:url(#rb-map-arrow)}
.rb-route-map .rm-arrow{fill:#d9714f}
.rb-navlist{display:grid;gap:12px;margin:0;padding:0;list-style:none}
.rb-ticket{padding:13px 16px 12px;background:#fffdf6;border:1.5px dashed #cdb693;border-radius:16px;box-shadow:0 4px 0 rgba(190,150,100,.1)}
.rb-ticket__head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 10px}
.rb-ticket__route{display:flex;flex-wrap:wrap;align-items:center;gap:4px 9px;margin:0;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:22px;font-weight:700;line-height:1.35;color:var(--ink);overflow-wrap:anywhere}
.rb-ticket__arrow{font-family:"Microsoft YaHei",sans-serif;font-weight:400;color:var(--coral)}
.rb-ticket__mode{display:inline-flex;align-items:center;gap:4px;padding:2px 10px;border-radius:999px;background:var(--green);color:#fff;font-size:12px;font-weight:600;white-space:nowrap}
.rb-ticket__meta{display:flex;flex-wrap:wrap;gap:3px 14px;margin:5px 0 0;font-size:12.5px;color:#7d6b56}
.rb-ticket__tip{margin:7px 0 0;padding:6px 10px;border-radius:10px;background:#fbf1de;font-size:13px;line-height:1.7;color:#6f6253;overflow-wrap:anywhere}
.rb-ticket__linkrow{margin:8px 0 0;font-size:12.5px}
.rb-maplink{display:inline-flex;align-items:center;gap:3px;color:#2f5d50;font-weight:700;text-decoration:none;border-bottom:1.5px dashed #8fb3a4}
.rb-maplink:hover{color:#b8553a;border-bottom-color:#d9714f}
.rb-empty{padding:14px 16px;background:#fffaf0;border:1.5px dashed #d6c09b;border-radius:16px;font-size:13px;color:#7d6b56}
.rb-empty p{margin:0}
.rb-empty p+p{margin-top:6px}
.rb-days{display:grid;gap:24px}
.rb-day{position:relative;padding:22px 20px 18px;background:#fffdf6;border:1.5px solid #ecd9b9;border-radius:20px;box-shadow:0 8px 0 rgba(190,150,100,.12)}
.rb-day::before{content:"";position:absolute;top:-12px;left:26px;width:92px;height:24px;background:repeating-linear-gradient(45deg,#bfd8c7 0 7px,#e4f0e2 7px 14px);transform:rotate(-3deg);clip-path:polygon(0 0,100% 0,97% 30%,100% 60%,96% 100%,0 100%,3% 60%,0 30%)}
.rb-day:nth-child(3n+2)::before{background:repeating-linear-gradient(45deg,#f2b77f 0 7px,#ffe4c0 7px 14px)}
.rb-day:nth-child(3n)::before{background:repeating-linear-gradient(45deg,#f4c9bb 0 7px,#ffe6da 7px 14px)}
.rb-day h2{margin:0 0 2px;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:25px;font-weight:700;line-height:1.35;color:var(--ink);overflow-wrap:anywhere}
.rb-day h3{margin:0 0 12px;font-family:'STKaiti','KaiTi',serif;font-size:19px;font-weight:700;line-height:1.5;letter-spacing:.02em;color:var(--coral-deep)}
.rb-items{position:relative;margin:0;padding:0;list-style:none}
.rb-items::before{content:"";position:absolute;left:42px;top:14px;bottom:14px;border-left:2px dashed #e3cda9}
.rb-item{position:relative;display:grid;grid-template-columns:76px minmax(0,1fr);gap:10px;align-items:start;padding:8px 0}
.rb-item__time{position:relative;z-index:1;justify-self:start;min-width:52px;margin-left:2px;padding:3px 9px;border-radius:999px;background:var(--kc,#8a7761);color:#fff;font-size:12px;font-weight:700;line-height:1.6;letter-spacing:.02em;text-align:center;white-space:nowrap;box-shadow:0 2px 0 rgba(120,80,50,.18)}
.rb-item.k-traffic{--kc:#5b7fa6;--kbg:#eaf1f8}
.rb-item.k-spot{--kc:#3f7a67;--kbg:#e6f1ea}
.rb-item.k-food{--kc:#c97a2e;--kbg:#fdf0dd}
.rb-item.k-stay{--kc:#8a6aa8;--kbg:#f2ecf8}
.rb-item.k-tip{--kc:#c4583a;--kbg:#fbe9e2}
.rb-item.k-other{--kc:#8a7761;--kbg:#f5eee2}
.rb-item__head{display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px}
.rb-item__title{margin:0;font-size:16px;font-weight:700;line-height:1.55;color:#2f3b33;overflow-wrap:anywhere}
.rb-kind{display:inline-flex;align-items:center;gap:3px;padding:1px 8px;border-radius:999px;background:var(--kbg,#f5eee2);color:var(--kc,#8a7761);font-size:11px;font-weight:700;line-height:1.65;white-space:nowrap}
.rb-item__detail{margin:2px 0 0;font-size:13.5px;line-height:1.72;color:#6f6253;overflow-wrap:anywhere}
.rb-daytip{margin:14px 0 0;padding:10px 14px;border-left:4px solid #f0b44a;border-radius:4px 14px 14px 14px;background:#fff3c9;box-shadow:2px 3px 0 rgba(200,160,90,.2);font-size:13px;line-height:1.75;color:#6b4a1a;overflow-wrap:anywhere}
.rb-daytip__label{margin-right:6px;font-family:'STKaiti','KaiTi',serif;font-size:15px;font-weight:700;color:#a66a1c;white-space:nowrap}
.rb-empty-line{margin:4px 0 0;font-size:13px;color:#8a7761}
.rb-prac{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.rb-note{position:relative;min-width:0;padding:16px 16px 14px;background:#fffdf6;border:1.5px solid #ecd9b9;border-radius:16px;box-shadow:0 5px 0 rgba(190,150,100,.1)}
.rb-note--wide{grid-column:1/-1}
.rb-note h3{margin:0 0 8px;font-family:'STKaiti','KaiTi',serif;font-size:20px;font-weight:700;line-height:1.4;color:var(--ink)}
.rb-note p{margin:0;font-size:13.5px;line-height:1.75;color:#6f6253;overflow-wrap:anywhere}
.rb-note p+p{margin-top:6px}
.rb-list{display:grid;gap:6px;margin:0;padding:0;list-style:none}
.rb-list li{position:relative;padding-left:18px;font-size:13.5px;line-height:1.7;color:#6f6253;overflow-wrap:anywhere}
.rb-list li::before{content:"✦";position:absolute;left:0;top:0;color:var(--coral);font-size:11px;line-height:2.1}
.rb-checks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 12px;margin:0;padding:0;list-style:none}
.rb-checks li{position:relative;padding-left:20px;font-size:13.5px;line-height:1.7;color:#6f6253;overflow-wrap:anywhere}
.rb-checks li::before{content:"";position:absolute;left:0;top:4px;width:12px;height:12px;border:1.5px solid #b99a6d;border-radius:3px;background:#fff}
.rb-budget{width:100%;border-collapse:collapse;table-layout:fixed;font-size:13px}
.rb-budget th{padding:5px 6px;border-bottom:1.5px solid #d6bd97;font-size:11.5px;font-weight:700;letter-spacing:.08em;color:#8a7761;text-align:left}
.rb-budget td{padding:8px 6px;border-bottom:1px dashed #e2cfae;line-height:1.6;color:#5f5142;vertical-align:top;overflow-wrap:anywhere}
.rb-budget th:nth-child(1),.rb-budget td:nth-child(1){width:27%}
.rb-budget th:nth-child(3),.rb-budget td:nth-child(3){width:25%;text-align:right;white-space:nowrap;font-weight:700;color:#a14f36}
.rb-budget td:nth-child(1){font-weight:700;color:#33453a}
.rb-budget-empty p{font-size:13.5px;line-height:1.75;color:#6f6253}
.rb-caveat{margin:8px 0 0;font-size:12px;line-height:1.65;color:#8a7761}
.rb-note__lead{margin:0 0 6px;font-size:12.5px;line-height:1.65;color:#8a7761}
.rb-sources{margin-top:36px;padding-top:16px;border-top:1.5px dashed #d2bd99}
.rb-sources h2{margin:0 0 8px;font-family:'STKaiti','KaiTi','Microsoft YaHei',serif;font-size:23px;font-weight:700;line-height:1.4;color:var(--ink)}
.rb-source-list{display:grid;gap:4px;margin:0 0 8px;padding:0;list-style:none;font-size:13px;line-height:1.7}
.rb-source-list li{overflow-wrap:anywhere}
.rb-source-list a{color:#2f5d50;font-weight:600;text-decoration:underline;text-decoration-style:dotted;text-underline-offset:3px}
.rb-source-list a:hover{color:var(--coral-deep)}
.rb-src-none{margin:0 0 8px;font-size:12.5px;color:#8a7761}
.rb-disclaimer{margin:8px 0 4px;font-size:12px;line-height:1.75;color:#8a7761;overflow-wrap:anywhere}
.rb-colophon{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;margin-top:8px;font-size:11.5px;letter-spacing:.02em;color:#9a8874}
.rb-footer{margin-top:26px;padding-top:14px;border-top:1.5px dashed #d2bd99;text-align:center;font-size:11.5px;letter-spacing:.14em;color:#9a8874}
@media (max-width:640px){
.rb-page{padding:24px 16px 18px}
.rb-cover{padding:36px 0 2px}
.rb-washi{top:-2px;left:-14px;width:112px;height:26px}
.rb-polaroid--a figcaption{display:none}
.rb-illus-note{display:block;margin:2px 0 8px;font-size:10.5px;line-height:1.5;color:#9a8874;text-align:center;letter-spacing:.02em}
.rb-title{font-size:34px}
.rb-sec{margin-top:30px}
.rb-sec h2{font-size:24px}
.rb-sec__sub{margin-left:0;margin-top:4px}
.rb-polaroids{padding:16px 0 52px}
.rb-polaroid--a{width:min(74%,300px);padding:8px 8px 6px}
.rb-polaroid--b{right:4%;width:min(40%,160px);padding:6px 6px 4px}
.rb-days-sticker{left:calc(50% - 148px);width:78px;height:78px;font-size:15px}
.rb-day{padding:18px 14px 14px}
.rb-day h2{font-size:21px}
.rb-day h3{font-size:17px}
.rb-items::before{left:34px}
.rb-item{grid-template-columns:64px minmax(0,1fr);gap:6px}
.rb-item__time{min-width:44px;padding:3px 7px;font-size:11px}
.rb-prac{grid-template-columns:1fr}
.rb-checks{grid-template-columns:1fr}
.rb-note{padding:14px}
.rb-ticket{padding:12px 12px 11px}
.rb-ticket__route{font-size:20px}
.rb-sec__head{gap:8px}
}
@media print{
body{background:#fff}
.rb-page{max-width:none;box-shadow:none;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.rb-day,.rb-note,.rb-ticket,.rb-map-card{break-inside:avoid}
}
"""


def _render_journal(d: dict) -> str:
    name = d.get("templateName") or _TEMPLATE_NAMES["rb-journal"]
    title = d["title"]
    out: list[str] = []
    add = out.append
    add("<!doctype html>")
    add("<html lang='zh-CN'>")
    add("<head>")
    add('<meta charset="utf-8">')
    add('<meta name="viewport" content="width=device-width, initial-scale=1">')
    add(f"<title>{_esc(title)} · {_esc(name)}</title>")
    add("<style>" + _JOURNAL_CSS + "</style>")
    add("</head>")
    add('<body class="rb-theme-cream">')
    add('<main class="rb-page">')

    # ---- cover ----
    add('<header class="rb-cover">')
    add('<span class="rb-washi" aria-hidden="true"></span>')
    add('<p class="rb-eyebrow">TRAVEL JOURNAL · 旅行手账</p>')
    add(f'<h1 class="rb-title">{_esc(title)}</h1>')
    if d["dateRange"]:
        add(f'<p class="rb-date">📅 {_esc(d["dateRange"])}</p>')
    if d["chips"]:
        add('<ul class="rb-chips">' + "".join(
            f'<li class="rb-chip"><span>{c["icon"]} {_esc(c["label"])}</span><b>{_esc(c["value"])}</b></li>'
            for c in d["chips"]
        ) + "</ul>")
    add('<div class="rb-polaroids">')
    if d["days"] > 1:
        sticker = f'{d["days"]} 天<br>{d["days"] - 1} 晚'
    elif d["days"] == 1:
        sticker = "1 天"
    else:
        sticker = "路书"
    add(f'<p class="rb-days-sticker">{sticker}</p>')
    add(f'<figure class="rb-polaroid rb-polaroid--a">{_art_journal_lake()}'
        f'<figcaption>{_ILLUSTRATION_NOTE}</figcaption></figure>')
    add(f'<figure class="rb-polaroid rb-polaroid--b">{_art_journal_town()}'
        '<figcaption>古城屋檐 · 插画</figcaption></figure>')
    add("</div>")
    add('<p class="rb-illus-note">图为主视觉插画 · 非实景照片</p>')
    if d["tags"]:
        add('<ul class="rb-tags">' + "".join(f'<li class="rb-tag">#{_esc(t)}</li>' for t in d["tags"]) + "</ul>")
    if d["interests"]:
        add(f'<p class="rb-interests">想体验：{_esc(" · ".join(d["interests"]))}</p>')
    add("</header>")

    # ---- route map ----
    add('<section class="rb-sec rb-route-sec" aria-labelledby="rb-h-route">')
    add('<div class="rb-sec__head"><span class="rb-sec__no" aria-hidden="true">01</span>'
        '<h2 id="rb-h-route">手绘路线图</h2></div>')
    add('<p class="rb-sec__sub">跟着虚线，一站一站慢慢走</p>')
    add('<div class="rb-map-card">')
    add(_route_svg(d["route"]))
    add('<div class="rb-legend"><span><i class="rb-legend__dot" aria-hidden="true"></i>停留点</span>'
        '<span><i class="rb-legend__dash" aria-hidden="true"></i>建议路线</span>'
        '<span class="rb-legend__note">示意图，非等比例地图</span></div>')
    add("</div>")
    add("</section>")

    # ---- navigation ----
    add('<section class="rb-sec rb-nav-sec" aria-labelledby="rb-h-nav">')
    add('<div class="rb-sec__head"><span class="rb-sec__no" aria-hidden="true">02</span>'
        '<h2 id="rb-h-nav">导航信息</h2></div>')
    add('<p class="rb-sec__sub">城际交通与市内移动的小抄</p>')
    if d["navigation"]:
        add('<ol class="rb-navlist">')
        for nav in d["navigation"]:
            icon = _mode_icon(nav["mode"])
            add('<li class="rb-ticket">')
            add('<div class="rb-ticket__head">'
                f'<p class="rb-ticket__route"><span>{_esc(nav["from"])}</span>'
                f'<span class="rb-ticket__arrow" aria-hidden="true">→</span><span>{_esc(nav["to"])}</span></p>'
                f'<span class="rb-ticket__mode">{icon} {_esc(nav["mode"])}</span></div>')
            meta = []
            if nav["duration"]:
                meta.append(f'<span>⏱ {_esc(nav["duration"])}</span>')
            if nav["distance"]:
                meta.append(f'<span>📏 {_esc(nav["distance"])}</span>')
            if meta:
                add('<p class="rb-ticket__meta">' + "".join(meta) + "</p>")
            if nav["tip"]:
                add(f'<p class="rb-ticket__tip">💡 {_esc(nav["tip"])}</p>')
            href = _amap_url(nav["to"] or nav["from"])
            if href:
                add(f'<p class="rb-ticket__linkrow"><a class="rb-maplink" href="{_esc(href)}" '
                    f'target="_blank" rel="noopener noreferrer">📍 在地图中查看 {_esc(nav["to"] or nav["from"])}</a></p>')
            add("</li>")
        add("</ol>")
    else:
        add('<div class="rb-empty"><p>城际交通与市内导航请在出发前用高德 / 百度地图复核。</p>')
        href = _amap_url(d["destination"])
        if href:
            add(f'<p><a class="rb-maplink" href="{_esc(href)}" target="_blank" rel="noopener noreferrer">'
                f'📍 在地图中查看 {_esc(d["destination"])}</a></p>')
        add("</div>")
    add("</section>")

    # ---- days ----
    add('<section class="rb-sec rb-days-sec" aria-labelledby="rb-h-days">')
    add('<div class="rb-sec__head"><span class="rb-sec__no" aria-hidden="true">03</span>'
        '<h2 id="rb-h-days">每日行程</h2></div>')
    add('<p class="rb-sec__sub">一天一页，把沿途的小事也记下来</p>')
    if d["tripDays"]:
        add('<div class="rb-days">')
        for day in d["tripDays"]:
            day_no = day["day"]
            parts = [f"第 {day_no} 天"]
            if day["date"]:
                parts.append(day["date"])
            if day["city"]:
                parts.append(day["city"])
            add(f'<section class="rb-day" id="day-{day_no}">')
            add(f'<h2>{_esc(" · ".join(parts))}</h2>')
            if day["theme"]:
                add(f'<h3>{_esc(day["theme"])}</h3>')
            if day["items"]:
                add('<ol class="rb-items">')
                for item in day["items"]:
                    icon, label = _KINDS[item["kind"]]
                    time_text = item["time"] or icon
                    add(f'<li class="rb-item k-{item["kind"]}">')
                    add(f'<span class="rb-item__time">{_esc(time_text)}</span>')
                    add('<div class="rb-item__main"><div class="rb-item__head">'
                        f'<h4 class="rb-item__title">{_esc(item["title"])}</h4>'
                        f'<span class="rb-kind">{icon} {label}</span></div>')
                    if item["detail"]:
                        add(f'<p class="rb-item__detail">{_esc(item["detail"])}</p>')
                    add("</div></li>")
                add("</ol>")
            else:
                add('<p class="rb-empty-line">这一天暂无具体安排。</p>')
            if day["tip"]:
                add(f'<p class="rb-daytip"><span class="rb-daytip__label">✎ 小贴士</span>{_esc(day["tip"])}</p>')
            add("</section>")
        add("</div>")
    else:
        add('<div class="rb-empty"><p>行程尚未生成，可以先补充每天的城市与安排。</p></div>')
    add("</section>")

    # ---- practical ----
    prac = d["practical"]
    add('<section class="rb-sec rb-practical-sec" aria-labelledby="rb-h-prac">')
    add('<div class="rb-sec__head"><span class="rb-sec__no" aria-hidden="true">04</span>'
        '<h2 id="rb-h-prac">实用信息</h2></div>')
    add('<p class="rb-sec__sub">出发前的小抄，收好不迷路</p>')
    add('<div class="rb-prac">')
    if prac["weather"]:
        add(f'<article class="rb-note"><h3>☀️ 天气穿衣</h3><p>{_esc(prac["weather"])}</p></article>')
    if prac["packing"]:
        add('<article class="rb-note"><h3>🧳 行李清单</h3><ul class="rb-checks">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["packing"]) + "</ul></article>")
    if prac["booking"]:
        add('<article class="rb-note"><h3>🎫 提前预订</h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["booking"]) + "</ul></article>")
    if prac["tips"]:
        add('<article class="rb-note"><h3>💡 避坑小贴士</h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["tips"]) + "</ul></article>")
    add('<article class="rb-note rb-note--wide"><h3>🧾 预算参考</h3>')
    if prac["budgetNote"]:
        add(f'<p class="rb-note__lead">{_esc(prac["budgetNote"])}</p>')
    if prac["budget"]:
        add('<table class="rb-budget"><thead><tr><th>项目</th><th>说明</th><th>金额</th></tr></thead><tbody>')
        for row in prac["budget"]:
            add(f'<tr><td>{_esc(row["item"])}</td><td>{_esc(row["note"])}</td><td>{_esc(row["amount"])}</td></tr>')
        add("</tbody></table>")
    else:
        add('<div class="rb-budget-empty"><p>尚未填写预算明细。</p></div>')
    add('<p class="rb-caveat">预算为估算，以实际预订为准。</p></article>')
    if d["notes"]:
        add(f'<article class="rb-note rb-note--wide"><h3>📝 旅行备注</h3><p>{_esc(d["notes"])}</p></article>')
    add("</div>")
    add("</section>")

    # ---- sources ----
    add('<section class="rb-sec rb-sources" aria-labelledby="rb-h-src">')
    add('<h2 id="rb-h-src">信息来源与声明</h2>')
    if d["sources"]:
        add('<ul class="rb-source-list">')
        for src in d["sources"]:
            if src["url"]:
                add(f'<li><a href="{_esc(src["url"])}" target="_blank" rel="noopener noreferrer">{_esc(src["title"])}</a></li>')
            else:
                add(f'<li>{_esc(src["title"])}</li>')
        add("</ul>")
    else:
        add('<p class="rb-src-none">本页未附外部来源链接。</p>')
    add(f'<p class="rb-disclaimer">{_esc(d["disclaimer"])}</p>')
    add(f'<div class="rb-colophon"><span>生成日期：{_esc(d["generatedAt"] or "—")}</span>'
        f'<span>模板：{_esc(name)}</span></div>')
    add("</section>")
    add(f'<footer class="rb-footer">MOVO 路书 · 可编辑 HTML · {_esc(name)}</footer>')
    add("</main>")
    add("</body>")
    add("</html>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Template 2 — 路线图攻略 (bold gradient cover / xiaohongshu guide)
# ---------------------------------------------------------------------------

_ROUTE_CSS = """
:root{--red:#ff2442;--red-soft:#fff1f3;--orange:#ff8a3d;--yellow:#ffd166;--teal:#16a3a8;--ink:#16181d;--muted:#6b7280;--line:#ffe1e5}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#fff4f5;color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;font-size:15px;line-height:1.75}
img,svg{max-width:100%}
a{color:inherit}
.rb-page{max-width:900px;margin:0 auto;padding:22px 22px 24px;background:#fff;box-shadow:0 0 0 1px rgba(255,36,66,.06),0 20px 60px rgba(255,36,66,.08)}
.rb-art{display:block;width:100%;height:auto}
.rb-cover{position:relative;overflow:hidden;padding:28px 30px 26px;border-radius:30px;color:#fff;background:linear-gradient(140deg,#ff2442 0%,#ff4f4a 42%,#ff8a3d 100%)}
.rb-cover::before{content:"";position:absolute;top:-130px;right:-110px;width:300px;height:300px;border-radius:50%;background:rgba(255,209,102,.26)}
.rb-cover::after{content:"";position:absolute;bottom:-120px;left:-90px;width:220px;height:220px;border-radius:50%;background:rgba(255,255,255,.12)}
.rb-cover>*{position:relative;z-index:1}
.rb-cover__top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:14px}
.rb-kicker{display:inline-flex;align-items:center;gap:5px;margin:0;padding:4px 12px;border-radius:999px;background:rgba(255,255,255,.2);border:1px solid rgba(255,255,255,.35);font-size:12px;font-weight:700;letter-spacing:.08em}
.rb-days-badge{display:inline-block;margin:0;padding:5px 14px;border-radius:999px;background:var(--yellow);color:#5a2a00;font-size:15px;font-weight:900;line-height:1.5;white-space:nowrap;box-shadow:0 3px 0 rgba(120,20,20,.22)}
.rb-cover h1{margin:0 0 10px;font-size:clamp(38px,6.4vw,62px);font-weight:900;line-height:1.12;letter-spacing:.01em;color:#fff;overflow-wrap:anywhere;text-wrap:balance;text-shadow:0 3px 0 rgba(150,16,30,.22)}
.rb-cover__date{margin:0 0 8px;font-size:13.5px;font-weight:600;letter-spacing:.02em;color:rgba(255,255,255,.92)}
.rb-cover__sub{margin:0 0 10px;font-size:14px;font-weight:800;line-height:1.8}
.rb-hl{display:inline-block;padding:1px 9px;border-radius:6px;background:var(--yellow);color:#5a2a00;transform:rotate(-.6deg)}
.rb-cover__path{margin:0 0 12px;font-size:13px;font-weight:700;color:#fff7d6;letter-spacing:.02em;overflow-wrap:anywhere}
.rb-chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 12px;padding:0;list-style:none}
.rb-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 12px;border-radius:999px;background:rgba(255,255,255,.2);border:1px solid rgba(255,255,255,.36);font-size:12.5px;font-weight:600;color:#fff}
.rb-chip span{opacity:.82;font-weight:500}
.rb-tags{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;padding:0;list-style:none}
.rb-tag{padding:3px 10px;border-radius:8px;background:#ffe9a8;color:#8a3c00;font-size:12px;font-weight:800}
.rb-tag:nth-child(even){background:#fff;color:#d81e3a;transform:rotate(1deg)}
.rb-interests{margin:0 0 4px;font-size:12.5px;color:rgba(255,255,255,.9)}
.rb-hero{position:relative;margin:18px 0 2px;padding:8px 8px 6px;border-radius:22px;background:#fff;box-shadow:0 12px 0 rgba(140,20,30,.18);transform:rotate(-1.1deg)}
.rb-hero .rb-art{border-radius:16px}
.rb-hero figcaption{margin:6px 4px 2px;font-size:11px;line-height:1.5;letter-spacing:.02em;color:#9a7a7a;text-align:center}
.rb-hero__stamp{position:absolute;top:-14px;right:-4px;padding:5px 11px;border-radius:999px;background:var(--yellow);color:#7a3a00;font-size:12px;font-weight:900;letter-spacing:.04em;transform:rotate(6deg);box-shadow:0 3px 0 rgba(120,60,0,.2);white-space:nowrap}
.rb-sec{margin-top:28px}
.rb-sec__eyebrow{display:block;margin:0 0 2px;font-size:11px;font-weight:800;letter-spacing:.18em;color:var(--red)}
.rb-sec h2{margin:0 0 6px;font-size:31px;font-weight:900;line-height:1.3;letter-spacing:.01em;color:var(--ink)}
.rb-mark{padding:0 3px;color:inherit;background:linear-gradient(180deg,transparent 52%,var(--yellow) 52%)}
.rb-sec__sub{margin:0 0 14px;font-size:13px;line-height:1.7;color:var(--muted)}
.rb-mapcard{position:relative;padding:20px 12px 12px;border:2px solid #ffe0e4;border-radius:26px;background:#fff;box-shadow:0 10px 0 rgba(255,36,66,.07)}
.rb-mapcard__tag{position:absolute;top:-13px;left:22px;padding:3px 12px;border-radius:999px;background:var(--red);color:#fff;font-size:11px;font-weight:800;letter-spacing:.12em}
.rb-route-map{display:block;width:100%;max-width:720px;height:auto;margin:0 auto}
.rb-legend{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:4px 14px;margin-top:2px;font-size:12px;color:var(--muted)}
.rb-legend__dot{display:inline-block;width:11px;height:11px;margin-right:4px;border-radius:50%;background:var(--red);vertical-align:-1px}
.rb-legend__dash{display:inline-block;width:24px;margin-right:4px;border-top:2.5px dashed #ff7a7a;vertical-align:3px}
.rb-legend__note{font-size:11.5px;color:#9ca3af}
.rb-route-map .rm-halo{fill:#fff0f1}
.rb-route-map .rm-dot{fill:#ff2442;stroke:#fff;stroke-width:4}
.rb-route-map .rm-node--1 .rm-dot{fill:#ff8a3d}
.rb-route-map .rm-node--2 .rm-dot{fill:#16a3a8}
.rb-route-map .rm-num{fill:#fff;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:24px;font-weight:900}
.rb-route-map .rm-city{fill:#16181d;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:26px;font-weight:900}
.rb-route-map .rm-days-bg{fill:#ffd166}
.rb-route-map .rm-days-text{fill:#6b3200;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:17px;font-weight:800}
.rb-route-map .rm-note{fill:#6b7280;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:19.5px}
.rb-route-map .rm-link{fill:none;stroke:#ff7a7a;stroke-width:3.5;stroke-linecap:round;stroke-dasharray:7 8;marker-end:url(#rb-map-arrow)}
.rb-route-map .rm-arrow{fill:#ff7a7a}
.rb-navlist{display:grid;gap:10px;margin:0;padding:0;list-style:none}
.rb-nav{display:grid;grid-template-columns:44px minmax(0,1fr);gap:4px 12px;align-items:start;padding:12px 14px;background:#fff;border:1.5px solid #ffe1e5;border-radius:18px;box-shadow:0 4px 0 rgba(255,36,66,.05)}
.rb-nav__icon{width:42px;height:42px;display:flex;align-items:center;justify-content:center;border-radius:50%;background:var(--red-soft);font-size:20px;line-height:1}
.rb-nav__body{min-width:0}
.rb-nav__route{display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px;margin:0;font-size:17px;font-weight:900;line-height:1.45;color:var(--ink);overflow-wrap:anywhere}
.rb-nav__route .arr{color:var(--red);font-weight:900}
.rb-nav__mode{display:inline-block;padding:1px 9px;border-radius:999px;background:#e3f7f7;color:#0d7c80;font-size:11.5px;font-weight:800;white-space:nowrap}
.rb-nav__meta{display:flex;flex-wrap:wrap;gap:4px 8px;margin:3px 0 0;font-size:12px;color:var(--muted)}
.rb-pill{display:inline-block;padding:1px 8px;border-radius:8px;background:#f4f5f7;color:#4b5563;font-size:12px;font-weight:600;white-space:nowrap}
.rb-nav__tip{margin:4px 0 0;font-size:12.5px;line-height:1.65;color:#6b7280;overflow-wrap:anywhere}
.rb-nav__link{margin:6px 0 0}
.rb-maplink{display:inline-flex;align-items:center;gap:3px;padding:4px 11px;border-radius:999px;background:var(--red);color:#fff;font-size:12px;font-weight:800;line-height:1.6;text-decoration:none;box-shadow:0 3px 0 rgba(180,20,40,.22);white-space:nowrap}
.rb-maplink:hover{background:#e01835}
.rb-empty{padding:14px 16px;background:#fffbe8;border:1.5px dashed #f2c94c;border-radius:16px;font-size:13px;color:#7a5a00}
.rb-empty p{margin:0}
.rb-empty p+p{margin-top:6px}
.rb-days{display:grid;gap:18px}
.rb-day{--dc:#ff2442;position:relative;padding:18px 18px 16px;background:#fff;border:1.5px solid #ffe1e4;border-left:7px solid var(--dc);border-radius:22px;box-shadow:0 8px 22px rgba(255,36,66,.07)}
.rb-day:nth-child(5n+2){--dc:#ff8a3d}
.rb-day:nth-child(5n+3){--dc:#16a3a8}
.rb-day:nth-child(5n+4){--dc:#7c5cff}
.rb-day:nth-child(5n+5){--dc:#d99a00}
.rb-day__head{display:flex;align-items:center;gap:12px}
.rb-day__num{flex:none;width:46px;height:46px;display:flex;align-items:center;justify-content:center;border-radius:50%;background:var(--dc);color:#fff;font-size:17px;font-weight:900;line-height:1;box-shadow:0 4px 0 rgba(0,0,0,.1)}
.rb-day__titles{min-width:0}
.rb-day h2{margin:0;font-size:21px;font-weight:900;line-height:1.35;color:var(--ink);overflow-wrap:anywhere}
.rb-day h3{margin:2px 0 0;font-size:16.5px;font-weight:800;line-height:1.45;color:var(--dc);overflow-wrap:anywhere}
.rb-items{margin:12px 0 0;padding:0;list-style:none}
.rb-item{display:grid;grid-template-columns:64px minmax(0,1fr);gap:10px;align-items:start;padding:11px 0;border-top:1px dashed #f3d9dd}
.rb-item__time{justify-self:start;min-width:46px;padding:2px 8px;border-radius:9px;background:var(--kbg,#f1f3f5);color:var(--kc,#4b5563);font-size:12px;font-weight:800;line-height:1.7;text-align:center;white-space:nowrap}
.rb-item.k-traffic{--kc:#2563eb;--kbg:#eaf1ff}
.rb-item.k-spot{--kc:#0f7f84;--kbg:#e4f7f7}
.rb-item.k-food{--kc:#c26a00;--kbg:#fff2d9}
.rb-item.k-stay{--kc:#6d4bd1;--kbg:#f0eaff}
.rb-item.k-tip{--kc:#d81e3a;--kbg:#ffe9ec}
.rb-item.k-other{--kc:#4b5563;--kbg:#f1f3f5}
.rb-item__head{display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px}
.rb-item__title{margin:0;font-size:16px;font-weight:800;line-height:1.55;color:#1f2430;overflow-wrap:anywhere}
.rb-kind{display:inline-flex;align-items:center;gap:3px;padding:1px 8px;border-radius:999px;background:var(--kbg,#f1f3f5);color:var(--kc,#4b5563);font-size:11px;font-weight:800;line-height:1.65;white-space:nowrap}
.rb-item__detail{margin:2px 0 0;font-size:13.5px;line-height:1.72;color:#5b6472;overflow-wrap:anywhere}
.rb-daytip{display:flex;gap:8px;align-items:flex-start;margin:12px 0 0;padding:10px 12px;border:1.5px dashed #f2c94c;border-radius:14px;background:#fff8d9}
.rb-daytip__flag{flex:none;margin-top:1px;padding:2px 8px;border-radius:8px;background:var(--red);color:#fff;font-size:11px;font-weight:900;line-height:1.65;letter-spacing:.04em;white-space:nowrap}
.rb-daytip p{margin:0;font-size:13px;line-height:1.7;color:#6b4a00;overflow-wrap:anywhere}
.rb-empty-line{margin:10px 0 0;font-size:13px;color:var(--muted)}
.rb-prac{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.rb-pcard{min-width:0;padding:16px 16px 14px;background:#fff;border:1.5px solid #ffe1e5;border-radius:20px;box-shadow:0 5px 0 rgba(255,36,66,.05)}
.rb-pcard--wide{grid-column:1/-1}
.rb-pcard--weather{background:#f0faff;border-color:#d3eefc}
.rb-pcard--packing{background:#f4fbf8;border-color:#d5ede4}
.rb-pcard--tips{background:#fffbe8;border-color:#ffe08a}
.rb-pcard h3{display:flex;align-items:center;gap:6px;margin:0 0 8px;font-size:16px;font-weight:900;line-height:1.5;color:#1f2430}
.rb-pcard p{margin:0;font-size:13.5px;line-height:1.75;color:#4b5563;overflow-wrap:anywhere}
.rb-pcard p+p{margin-top:6px}
.rb-list{display:grid;gap:6px;margin:0;padding:0;list-style:none}
.rb-list li{position:relative;padding-left:16px;font-size:13.5px;line-height:1.7;color:#4b5563;overflow-wrap:anywhere}
.rb-list li::before{content:"•";position:absolute;left:2px;top:0;color:var(--red);font-weight:900}
.rb-checks{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.rb-checks li{padding:2px 10px;border:1px solid #cfe8de;border-radius:999px;background:#fff;font-size:12.5px;line-height:1.7;color:#3f5b50;overflow-wrap:anywhere}
.rb-checks li::before{content:"✓ ";color:#0f8a72;font-weight:900}
.rb-budget{width:100%;border-collapse:collapse;table-layout:fixed;font-size:13px}
.rb-budget th{padding:7px 8px;background:#fff1f3;color:#b91c2c;font-size:12px;font-weight:800;text-align:left}
.rb-budget th:first-child{border-radius:10px 0 0 10px}
.rb-budget th:last-child{border-radius:0 10px 10px 0}
.rb-budget td{padding:8px 8px;border-bottom:1px solid #ffe7ea;line-height:1.6;color:#4b5563;vertical-align:top;overflow-wrap:anywhere}
.rb-budget th:nth-child(1),.rb-budget td:nth-child(1){width:27%}
.rb-budget th:nth-child(3),.rb-budget td:nth-child(3){width:25%;text-align:right;font-weight:800;color:#d81e3a}
.rb-budget td:nth-child(1){font-weight:800;color:#1f2430}
.rb-budget-empty p{font-size:13.5px;line-height:1.75;color:#4b5563}
.rb-caveat{margin:8px 0 0;font-size:12px;line-height:1.65;color:#9ca3af}
.rb-note__lead{margin:0 0 6px;font-size:12.5px;line-height:1.65;color:#6b7280}
.rb-sources{margin-top:30px;padding:16px 18px 14px;border:1.5px solid #ffe1e5;border-radius:20px;background:#fffafb}
.rb-sources h2{margin:0 0 8px;font-size:21px;font-weight:900;line-height:1.4;color:var(--ink)}
.rb-source-list{display:grid;gap:4px;margin:0 0 8px;padding:0;list-style:none;font-size:13px;line-height:1.7}
.rb-source-list li{overflow-wrap:anywhere}
.rb-source-list a{color:#d81e3a;font-weight:600;text-decoration:underline;text-underline-offset:3px}
.rb-src-none{margin:0 0 8px;font-size:12.5px;color:#9ca3af}
.rb-disclaimer{margin:8px 0 4px;font-size:12px;line-height:1.75;color:#8b95a1;overflow-wrap:anywhere}
.rb-colophon{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;margin-top:8px;font-size:11.5px;color:#9ca3af}
.rb-cta{margin:20px 0 0;padding:14px 16px;border-radius:18px;background:linear-gradient(120deg,#ff2442,#ff8a3d);color:#fff;text-align:center}
.rb-cta p{margin:0;font-size:15px;font-weight:900;letter-spacing:.04em}
.rb-footer{margin-top:20px;padding-top:14px;border-top:1px solid #ffe1e5;text-align:center;font-size:11.5px;letter-spacing:.1em;color:#9ca3af}
@media (max-width:640px){
.rb-page{padding:12px 14px 18px}
.rb-cover{padding:22px 18px 18px;border-radius:24px}
.rb-cover h1{font-size:36px;line-height:1.22}
.rb-hero{margin:14px 0 2px;padding:6px 6px 5px}
.rb-sec{margin-top:24px}
.rb-sec h2{font-size:25px}
.rb-day{padding:15px 12px 13px;border-left-width:6px;border-radius:18px}
.rb-day__head{gap:9px}
.rb-day__num{width:38px;height:38px;font-size:14px}
.rb-day h2{font-size:18px}
.rb-day h3{font-size:15px}
.rb-item{grid-template-columns:56px minmax(0,1fr);gap:8px}
.rb-prac{grid-template-columns:1fr}
.rb-pcard{padding:14px 13px 12px}
.rb-nav{padding:11px 11px 10px;grid-template-columns:38px minmax(0,1fr);gap:4px 10px}
.rb-nav__icon{width:36px;height:36px;font-size:17px}
.rb-nav__route{font-size:16px}
.rb-sources{padding:14px 13px 12px}
}
@media print{
body{background:#fff}
.rb-page{max-width:none;box-shadow:none;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.rb-day,.rb-pcard,.rb-nav,.rb-mapcard{break-inside:avoid}
}
"""


def _render_route(d: dict) -> str:
    name = d.get("templateName") or _TEMPLATE_NAMES["rb-route"]
    title = d["title"]
    out: list[str] = []
    add = out.append
    add("<!doctype html>")
    add("<html lang='zh-CN'>")
    add("<head>")
    add('<meta charset="utf-8">')
    add('<meta name="viewport" content="width=device-width, initial-scale=1">')
    add(f"<title>{_esc(title)} · {_esc(name)}</title>")
    add("<style>" + _ROUTE_CSS + "</style>")
    add("</head>")
    add('<body class="rb-theme-bold">')
    add('<main class="rb-page">')

    # ---- cover ----
    add('<header class="rb-cover">')
    add('<div class="rb-cover__top"><p class="rb-kicker">路线图攻略 · TRAVEL GUIDE</p>')
    compact_days = d["days_label"].replace(" ", "")
    if compact_days:
        add(f'<p class="rb-days-badge">{_esc(compact_days)}</p>')
    add("</div>")
    add(f'<h1>{_esc(title)}</h1>')
    if d["dateRange"]:
        add(f'<p class="rb-cover__date">📅 {_esc(d["dateRange"])}</p>')
    add('<p class="rb-cover__sub"><span class="rb-hl">路线不绕 · 行程不赶 · 直接抄作业</span></p>')
    if d["route"]:
        path_names = " → ".join(_clip(n["name"], 10) for n in d["route"])
        add(f'<p class="rb-cover__path">全程 {len(d["route"])} 站：{_esc(path_names)}</p>')
    if d["chips"]:
        add('<ul class="rb-chips">' + "".join(
            f'<li class="rb-chip"><span>{c["icon"]} {_esc(c["label"])}</span>{_esc(c["value"])}</li>'
            for c in d["chips"]
        ) + "</ul>")
    if d["tags"]:
        add('<ul class="rb-tags">' + "".join(f'<li class="rb-tag">#{_esc(t)}</li>' for t in d["tags"]) + "</ul>")
    if d["interests"]:
        add(f'<p class="rb-interests">想体验：{_esc(" · ".join(d["interests"]))}</p>')
    add(f'<figure class="rb-hero"><span class="rb-hero__stamp">直接抄作业</span>{_art_route_snow()}'
        '<figcaption>主视觉插画 · 非实景照片</figcaption></figure>')
    add("</header>")

    # ---- route map ----
    add('<section class="rb-sec rb-route-sec" aria-labelledby="rb-h-route">')
    add('<p class="rb-sec__eyebrow">ROUTE MAP</p>')
    add('<h2 id="rb-h-route">一张图看懂<mark class="rb-mark">路线图</mark></h2>')
    add(f'<p class="rb-sec__sub">{len(d["route"])} 站停留 · 顺序就是路线，照着走不绕路。</p>')
    add('<div class="rb-mapcard"><span class="rb-mapcard__tag">ROUTE MAP</span>')
    add(_route_svg(d["route"]))
    add('<div class="rb-legend"><span><i class="rb-legend__dot" aria-hidden="true"></i>停留点</span>'
        '<span><i class="rb-legend__dash" aria-hidden="true"></i>建议路线</span>'
        '<span class="rb-legend__note">示意图，非等比例地图</span></div>')
    add("</div>")
    add("</section>")

    # ---- navigation ----
    add('<section class="rb-sec rb-nav-sec" aria-labelledby="rb-h-nav">')
    add('<p class="rb-sec__eyebrow">GETTING AROUND</p>')
    add('<h2 id="rb-h-nav"><mark class="rb-mark">导航</mark>信息</h2>')
    add('<p class="rb-sec__sub">城际怎么走、要多久，先看这里；班次与票价以官方渠道为准。</p>')
    if d["navigation"]:
        add('<ol class="rb-navlist">')
        for nav in d["navigation"]:
            icon = _mode_icon(nav["mode"])
            add('<li class="rb-nav">')
            add(f'<span class="rb-nav__icon" aria-hidden="true">{icon}</span>')
            add('<div class="rb-nav__body">')
            add(f'<p class="rb-nav__route"><span>{_esc(nav["from"])}</span>'
                f'<span class="arr" aria-hidden="true">→</span><span>{_esc(nav["to"])}</span>'
                f'<span class="rb-nav__mode">{icon} {_esc(nav["mode"])}</span></p>')
            meta = []
            if nav["duration"]:
                meta.append(f'<span class="rb-pill">⏱ {_esc(nav["duration"])}</span>')
            if nav["distance"]:
                meta.append(f'<span class="rb-pill">📏 {_esc(nav["distance"])}</span>')
            if meta:
                add('<p class="rb-nav__meta">' + "".join(meta) + "</p>")
            if nav["tip"]:
                add(f'<p class="rb-nav__tip">💡 {_esc(nav["tip"])}</p>')
            keyword = nav["to"] or nav["from"]
            href = _amap_url(keyword)
            if href:
                add(f'<p class="rb-nav__link"><a class="rb-maplink" href="{_esc(href)}" '
                    f'target="_blank" rel="noopener noreferrer">📍 在地图中查看 {_esc(keyword)}</a></p>')
            add("</div></li>")
        add("</ol>")
    else:
        add('<div class="rb-empty"><p>城际交通与市内导航请在出发前用高德 / 百度地图复核。</p>')
        href = _amap_url(d["destination"])
        if href:
            add(f'<p><a class="rb-maplink" href="{_esc(href)}" target="_blank" rel="noopener noreferrer">'
                f'📍 在地图中查看 {_esc(d["destination"])}</a></p>')
        add("</div>")
    add("</section>")

    # ---- days ----
    add('<section class="rb-sec rb-days-sec" aria-labelledby="rb-h-days">')
    add('<p class="rb-sec__eyebrow">DAY BY DAY</p>')
    add('<h2 id="rb-h-days"><mark class="rb-mark">每日行程</mark></h2>')
    add('<p class="rb-sec__sub">一天一张卡片，时间、地点、怎么玩都写清楚。</p>')
    if d["tripDays"]:
        add('<div class="rb-days">')
        for day in d["tripDays"]:
            day_no = day["day"]
            parts = [f"第 {day_no} 天"]
            if day["date"]:
                parts.append(day["date"])
            if day["city"]:
                parts.append(day["city"])
            add(f'<section class="rb-day" id="day-{day_no}">')
            add('<div class="rb-day__head">'
                f'<span class="rb-day__num" aria-hidden="true">{day_no:02d}</span>'
                '<div class="rb-day__titles">')
            add(f'<h2>{_esc(" · ".join(parts))}</h2>')
            if day["theme"]:
                add(f'<h3>{_esc(day["theme"])}</h3>')
            add("</div></div>")
            if day["items"]:
                add('<ol class="rb-items">')
                for item in day["items"]:
                    icon, label = _KINDS[item["kind"]]
                    time_text = item["time"] or icon
                    add(f'<li class="rb-item k-{item["kind"]}">')
                    add(f'<span class="rb-item__time">{_esc(time_text)}</span>')
                    add('<div class="rb-item__main"><div class="rb-item__head">'
                        f'<h4 class="rb-item__title">{_esc(item["title"])}</h4>'
                        f'<span class="rb-kind">{icon} {label}</span></div>')
                    if item["detail"]:
                        add(f'<p class="rb-item__detail">{_esc(item["detail"])}</p>')
                    add("</div></li>")
                add("</ol>")
            else:
                add('<p class="rb-empty-line">这一天暂无具体安排。</p>')
            if day["tip"]:
                add('<div class="rb-daytip"><span class="rb-daytip__flag">🚩 避坑</span>'
                    f'<p>{_esc(day["tip"])}</p></div>')
            add("</section>")
        add("</div>")
    else:
        add('<div class="rb-empty"><p>行程尚未生成，可以先补充每天的城市与安排。</p></div>')
    add("</section>")

    # ---- practical ----
    prac = d["practical"]
    add('<section class="rb-sec rb-practical-sec" aria-labelledby="rb-h-prac">')
    add('<p class="rb-sec__eyebrow">PRACTICAL</p>')
    add('<h2 id="rb-h-prac"><mark class="rb-mark">实用信息</mark></h2>')
    add('<p class="rb-sec__sub">天气、行李、预订、预算，一次备齐。</p>')
    add('<div class="rb-prac">')
    if prac["weather"]:
        add(f'<article class="rb-pcard rb-pcard--weather"><h3>🌤 天气穿衣</h3><p>{_esc(prac["weather"])}</p></article>')
    if prac["packing"]:
        add('<article class="rb-pcard rb-pcard--packing"><h3>🎒 行李清单</h3><ul class="rb-checks">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["packing"]) + "</ul></article>")
    if prac["booking"]:
        add('<article class="rb-pcard rb-pcard--booking"><h3>🎫 提前预订</h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["booking"]) + "</ul></article>")
    if prac["tips"]:
        add('<article class="rb-pcard rb-pcard--tips"><h3>🚩 避坑小贴士</h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["tips"]) + "</ul></article>")
    add('<article class="rb-pcard rb-pcard--wide rb-pcard--budget"><h3>💰 预算参考</h3>')
    if prac["budgetNote"]:
        add(f'<p class="rb-note__lead">{_esc(prac["budgetNote"])}</p>')
    if prac["budget"]:
        add('<table class="rb-budget"><thead><tr><th>项目</th><th>说明</th><th>金额</th></tr></thead><tbody>')
        for row in prac["budget"]:
            add(f'<tr><td>{_esc(row["item"])}</td><td>{_esc(row["note"])}</td><td>{_esc(row["amount"])}</td></tr>')
        add("</tbody></table>")
    else:
        add('<div class="rb-budget-empty"><p>尚未填写预算明细。</p></div>')
    add('<p class="rb-caveat">预算为估算，以实际预订为准。</p></article>')
    if d["notes"]:
        add(f'<article class="rb-pcard rb-pcard--wide"><h3>📝 旅行备注</h3><p>{_esc(d["notes"])}</p></article>')
    add("</div>")
    add("</section>")

    # ---- sources ----
    add('<section class="rb-sec rb-sources" aria-labelledby="rb-h-src">')
    add('<h2 id="rb-h-src">信息来源与声明</h2>')
    if d["sources"]:
        add('<ul class="rb-source-list">')
        for src in d["sources"]:
            if src["url"]:
                add(f'<li><a href="{_esc(src["url"])}" target="_blank" rel="noopener noreferrer">{_esc(src["title"])}</a></li>')
            else:
                add(f'<li>{_esc(src["title"])}</li>')
        add("</ul>")
    else:
        add('<p class="rb-src-none">本页未附外部来源链接。</p>')
    add(f'<p class="rb-disclaimer">{_esc(d["disclaimer"])}</p>')
    add(f'<div class="rb-colophon"><span>生成日期：{_esc(d["generatedAt"] or "—")}</span>'
        f'<span>模板：{_esc(name)}</span></div>')
    add("</section>")
    add('<div class="rb-cta"><p>收藏这份路书，出发不迷路 ✈️</p></div>')
    add(f'<footer class="rb-footer">MOVO 路书 · 可编辑 HTML · {_esc(name)}</footer>')
    add("</main>")
    add("</body>")
    add("</html>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Template 3 — 胶片杂志 (film magazine / muted editorial)
# ---------------------------------------------------------------------------

_FILM_CSS = """
:root{--ivory:#f2ede2;--paper:#f8f4ea;--forest:#203a30;--forest-2:#2f4a3e;--sage:#7e8f7c;--ochre:#b08a55;--rose:#b47b6b;--ink:#1f2a24;--muted:#667065;--hair:rgba(31,42,36,.16)}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#d9d2c2;color:var(--ink);font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:15px;line-height:1.8}
img,svg{max-width:100%}
a{color:inherit}
.rb-page{max-width:900px;margin:0 auto;background-color:var(--ivory);background-image:radial-gradient(rgba(32,58,48,.05) .7px,transparent 1px);background-size:5px 5px;box-shadow:0 18px 50px rgba(32,58,48,.16);overflow:hidden}
.rb-art{display:block;width:100%;height:auto}
.rb-cover{position:relative;padding:26px 34px 28px;color:#f3eee0;background:radial-gradient(120% 90% at 82% 0%,#2f5244 0%,#203a30 58%,#1b3128 100%);overflow:hidden}
.rb-cover::before{content:"";position:absolute;inset:0;background-image:radial-gradient(rgba(255,255,255,.09) .6px,transparent .9px),radial-gradient(rgba(0,0,0,.12) .6px,transparent .9px);background-size:4px 4px,6px 6px;background-position:0 0,2px 3px;opacity:.55;pointer-events:none}
.rb-cover>*{position:relative;z-index:1}
.rb-masthead{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 14px;margin:0;font-size:11px;letter-spacing:.24em;color:#c6d0bd;text-transform:uppercase}
.rb-masthead p{margin:0}
.rb-double-rule{height:6px;margin:9px 0 18px;border-top:1px solid rgba(243,238,224,.55);border-bottom:1px solid rgba(243,238,224,.55)}
.rb-issue{margin:0 0 10px;font-size:11px;letter-spacing:.28em;color:#b7c3ae}
.rb-title{margin:0 0 12px;font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:clamp(36px,5.6vw,54px);font-weight:700;line-height:1.24;letter-spacing:.02em;color:#f6f1e3;overflow-wrap:anywhere;text-wrap:balance}
.rb-date{margin:0 0 14px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;letter-spacing:.16em;color:#b9c4b0}
.rb-chips{display:flex;flex-wrap:wrap;gap:7px;margin:0 0 8px;padding:0;list-style:none}
.rb-chip{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border:1px solid rgba(243,238,224,.3);border-radius:2px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;letter-spacing:.04em;color:#ece5d2}
.rb-chip span{color:#aebba8}
.rb-tags{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.rb-tag{padding:2px 9px;border-radius:2px;background:rgba(243,238,224,.12);font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:11.5px;letter-spacing:.04em;color:#e6dfcb}
.rb-interests{margin:8px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;letter-spacing:.04em;color:#aebba8}
.rb-filmphoto{margin:22px 0 16px;padding:0 0 5px;background:#18291f;border-radius:3px;box-shadow:0 18px 32px rgba(0,0,0,.3)}
.rb-sprocket{height:22px;background-color:#18291f;background-image:repeating-linear-gradient(90deg,#e9dfca 0 11px,transparent 11px 30px);background-size:30px 10px;background-position:center;background-repeat:repeat-x}
.rb-filmphoto__img{position:relative;margin:0 14px;overflow:hidden;border-radius:2px;background:#cbbfa4}
.rb-filmphoto .rb-art{display:block;width:100%;height:auto}
.rb-grain::after{content:"";position:absolute;inset:0;background-image:radial-gradient(rgba(255,255,255,.12) .6px,transparent .8px),radial-gradient(rgba(0,0,0,.14) .6px,transparent .8px);background-size:3px 3px,5px 5px;background-position:0 0,2px 2px;opacity:.55;pointer-events:none}
.rb-filmphoto figcaption{padding:8px 12px 3px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:11px;line-height:1.6;letter-spacing:.06em;color:#a8b3a4;text-align:center}
.rb-cover__foot{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px}
.rb-days-badge{margin:0;padding:0 0 2px;border-bottom:1px solid rgba(240,232,214,.35);font-family:Georgia,'Songti SC',serif;font-size:22px;line-height:1.5;letter-spacing:.06em;color:#f0e8d6;white-space:nowrap}
.rb-body{padding:0 34px 28px}
.rb-sec{margin-top:34px}
.rb-sec__head{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 12px;margin:0 0 12px;padding-top:10px;border-top:1.5px solid var(--forest)}
.rb-sec__no{font-family:Georgia,serif;font-size:11px;letter-spacing:.14em;color:var(--ochre);white-space:nowrap}
.rb-sec h2{margin:0;font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:30px;font-weight:700;line-height:1.3;letter-spacing:.03em;color:var(--forest)}
.rb-sec__en{margin-left:auto;font-family:Georgia,serif;font-size:10.5px;letter-spacing:.24em;color:var(--sage);white-space:nowrap}
.rb-sec__sub{margin:-4px 0 14px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12.5px;letter-spacing:.03em;color:var(--muted)}
.rb-mapcard{padding:14px 10px 10px;border:1px solid var(--hair);border-radius:2px;background:var(--paper)}
.rb-route-map{display:block;width:100%;max-width:720px;height:auto;margin:0 auto}
.rb-legend{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:4px 14px;margin-top:2px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;color:var(--muted)}
.rb-legend__dot{display:inline-block;width:11px;height:11px;margin-right:4px;border-radius:50%;background:var(--forest);vertical-align:-1px}
.rb-legend__dash{display:inline-block;width:24px;margin-right:4px;border-top:2.5px dotted #7e8f7c;vertical-align:3px}
.rb-legend__note{font-size:11.5px;color:#8d978a}
.rb-route-map .rm-halo{fill:none;stroke:#9fae9b;stroke-width:1.6;stroke-dasharray:2 6;stroke-linecap:round}
.rb-route-map .rm-dot{fill:#203a30;stroke:#f8f4ea;stroke-width:3}
.rb-route-map .rm-num{fill:#f3eee0;font-family:Georgia,'Songti SC','SimSun',serif;font-size:23px;font-weight:700}
.rb-route-map .rm-city{fill:#1f2a24;font-family:Georgia,'Songti SC','SimSun',serif;font-size:27px;font-weight:700}
.rb-route-map .rm-days-bg{fill:none;stroke:#b08a55;stroke-width:1.4}
.rb-route-map .rm-days-text{fill:#8a6537;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:16.5px;letter-spacing:.06em}
.rb-route-map .rm-note{fill:#667065;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:19.5px}
.rb-route-map .rm-link{fill:none;stroke:#7e8f7c;stroke-width:2.4;stroke-linecap:round;stroke-dasharray:1 8;marker-end:url(#rb-map-arrow)}
.rb-route-map .rm-arrow{fill:#7e8f7c}
.rb-navlist{margin:0;padding:0;list-style:none}
.rb-nav{display:grid;grid-template-columns:44px minmax(0,1fr);gap:2px 14px;align-items:start;padding:14px 0;border-top:1px solid var(--hair)}
.rb-nav:first-child{border-top:none;padding-top:2px}
.rb-nav__icon{width:40px;height:40px;display:flex;align-items:center;justify-content:center;border:1px solid var(--hair);border-radius:50%;font-size:18px;line-height:1;background:var(--paper)}
.rb-nav__body{min-width:0}
.rb-nav__route{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 9px;margin:0;font-family:Georgia,'Songti SC','SimSun',serif;font-size:20px;font-weight:700;line-height:1.5;color:var(--forest);overflow-wrap:anywhere}
.rb-nav__route .arr{color:var(--ochre);font-family:Georgia,serif}
.rb-nav__mode{display:inline-block;padding:0 8px;border:1px solid rgba(176,138,85,.55);border-radius:2px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:11px;font-weight:600;letter-spacing:.08em;color:#8a6537;white-space:nowrap}
.rb-nav__meta{display:flex;flex-wrap:wrap;gap:3px 14px;margin:3px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;letter-spacing:.04em;color:var(--muted)}
.rb-nav__tip{margin:4px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12.5px;line-height:1.75;color:#5d6a60;overflow-wrap:anywhere}
.rb-nav__link{margin:5px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px}
.rb-maplink{display:inline-flex;align-items:center;gap:3px;color:#2f4a3e;font-weight:600;letter-spacing:.03em;text-decoration:none;border-bottom:1px solid #b08a55}
.rb-maplink:hover{color:#8a6537}
.rb-empty{padding:12px 14px;border:1px dashed rgba(31,42,36,.24);border-radius:2px;background:var(--paper);font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13px;color:#5d6a60}
.rb-empty p{margin:0}
.rb-empty p+p{margin-top:6px}
.rb-days{display:grid}
.rb-day{display:grid;grid-template-columns:92px minmax(0,1fr);gap:14px 20px;padding:22px 0 20px;border-top:1px solid var(--hair)}
.rb-day:first-child{border-top:none;padding-top:2px}
.rb-day__side{display:flex;flex-direction:column;align-items:flex-start}
.rb-day__big{font-family:Georgia,'Songti SC','SimSun',serif;font-size:62px;font-weight:700;line-height:.95;letter-spacing:-.02em;color:#c2ad88}
.rb-day__label{margin-top:7px;font-family:Georgia,serif;font-size:10px;letter-spacing:.24em;color:var(--sage)}
.rb-day__main{min-width:0}
.rb-day h2{margin:0;font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:22px;font-weight:700;line-height:1.45;color:var(--forest);overflow-wrap:anywhere}
.rb-day h3{margin:2px 0 10px;font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:19px;font-weight:400;line-height:1.5;letter-spacing:.02em;color:#3e5347;overflow-wrap:anywhere}
.rb-items{margin:0;padding:0;list-style:none}
.rb-item{display:grid;grid-template-columns:62px minmax(0,1fr);gap:10px;padding:11px 0;border-top:1px solid rgba(31,42,36,.12)}
.rb-item:first-child{border-top:none;padding-top:2px}
.rb-item__time{padding-top:4px;font-family:Georgia,serif;font-size:12px;letter-spacing:.08em;color:var(--ochre);white-space:nowrap}
.rb-item__head{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 10px}
.rb-item__title{margin:0;font-family:Georgia,'Songti SC','SimSun','Noto Serif SC',serif;font-size:18px;font-weight:700;line-height:1.5;color:#1f2a24;overflow-wrap:anywhere}
.rb-kind{font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:10.5px;letter-spacing:.1em;color:var(--sage);white-space:nowrap}
.rb-item__detail{margin:2px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13.5px;line-height:1.8;color:#4f5b53;overflow-wrap:anywhere}
.rb-daytip{display:flex;gap:10px;align-items:flex-start;margin:10px 0 0;padding:8px 12px;border-left:2px solid var(--ochre);background:linear-gradient(90deg,rgba(176,138,85,.13),rgba(176,138,85,0))}
.rb-daytip__label{flex:none;padding-top:3px;font-family:Georgia,'Songti SC',serif;font-size:11px;letter-spacing:.1em;color:#8a6537;white-space:nowrap}
.rb-daytip p{margin:0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13px;line-height:1.75;color:#4f5b53;overflow-wrap:anywhere}
.rb-empty-line{margin:8px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13px;color:var(--muted)}
.rb-prac{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 28px}
.rb-pcard{min-width:0;padding:13px 0 15px;border-top:1px solid var(--hair)}
.rb-pcard--wide{grid-column:1/-1}
.rb-pcard h3{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 8px;margin:0 0 6px;font-family:Georgia,'Songti SC','SimSun',serif;font-size:19px;font-weight:700;line-height:1.5;color:var(--forest)}
.rb-pcard h3 .rb-en{font-family:Georgia,serif;font-size:10px;font-weight:400;letter-spacing:.2em;color:var(--sage)}
.rb-pcard p{margin:0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13.5px;line-height:1.8;color:#4f5b53;overflow-wrap:anywhere}
.rb-pcard p+p{margin-top:6px}
.rb-list{display:grid;gap:5px;margin:0;padding:0;list-style:none}
.rb-list li{position:relative;padding-left:18px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13.5px;line-height:1.75;color:#4f5b53;overflow-wrap:anywhere}
.rb-list li::before{content:"—";position:absolute;left:0;top:0;color:var(--ochre);font-size:11px;line-height:2.2}
.rb-checks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 16px;margin:0;padding:0;list-style:none}
.rb-checks li{position:relative;padding-left:18px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13px;line-height:1.75;color:#4f5b53;overflow-wrap:anywhere}
.rb-checks li::before{content:"";position:absolute;left:0;top:6px;width:8px;height:8px;border:1px solid var(--sage);background:transparent}
.rb-budget{width:100%;border-collapse:collapse;table-layout:fixed;font-size:13.5px}
.rb-budget th{padding:5px 4px;border-bottom:1.5px solid var(--forest);font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:10.5px;font-weight:600;letter-spacing:.16em;color:var(--sage);text-align:left}
.rb-budget td{padding:8px 4px;border-bottom:1px solid rgba(31,42,36,.12);line-height:1.65;color:#4f5b53;vertical-align:top;overflow-wrap:anywhere}
.rb-budget th:nth-child(1),.rb-budget td:nth-child(1){width:28%}
.rb-budget th:nth-child(3),.rb-budget td:nth-child(3){width:24%;text-align:right}
.rb-budget td:nth-child(1){font-family:Georgia,'Songti SC','SimSun',serif;font-size:15px;color:#1f2a24}
.rb-budget td:nth-child(3){font-family:Georgia,'Songti SC',serif;font-size:14px;color:var(--forest);font-weight:600}
.rb-budget-empty p{font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13.5px;line-height:1.8;color:#4f5b53}
.rb-caveat{margin:8px 0 0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;line-height:1.65;color:#7b867c}
.rb-note__lead{margin:0 0 6px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12.5px;line-height:1.7;color:#667065}
.rb-sources{margin-top:34px}
.rb-sources .rb-sec__head{border-top:1.5px solid var(--forest)}
.rb-source-list{display:grid;gap:4px;margin:0 0 10px;padding:0;list-style:none;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12.5px;line-height:1.75}
.rb-source-list li{overflow-wrap:anywhere}
.rb-source-list a{color:#2f4a3e;font-weight:600;text-decoration:underline;text-decoration-color:#b08a55;text-underline-offset:3px}
.rb-src-none{margin:0 0 8px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12.5px;color:#7b867c}
.rb-disclaimer{margin:8px 0 4px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:12px;line-height:1.8;color:#667065;overflow-wrap:anywhere}
.rb-colophon{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;margin-top:8px;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:11.5px;letter-spacing:.03em;color:#7b867c}
.rb-footer{margin-top:26px;padding-top:14px;border-top:1px solid var(--hair);text-align:center;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:11px;letter-spacing:.18em;color:#7b867c}
@media (max-width:640px){
.rb-cover{padding:20px 18px 22px}
.rb-title{font-size:32px}
.rb-filmphoto{margin:16px 0 14px}
.rb-filmphoto__img{margin:0 8px}
.rb-body{padding:0 18px 22px}
.rb-sec{margin-top:28px}
.rb-sec h2{font-size:25px}
.rb-sec__en{display:none}
.rb-day{grid-template-columns:52px minmax(0,1fr);gap:8px 12px;padding:18px 0 16px}
.rb-day__big{font-size:42px}
.rb-day__label{display:none}
.rb-day h2{font-size:19px}
.rb-day h3{font-size:16.5px}
.rb-item{grid-template-columns:54px minmax(0,1fr);gap:8px}
.rb-item__time{font-size:11px}
.rb-item__title{font-size:16.5px}
.rb-prac{grid-template-columns:1fr}
.rb-checks{grid-template-columns:1fr}
.rb-nav{grid-template-columns:36px minmax(0,1fr);gap:2px 10px}
.rb-nav__icon{width:34px;height:34px;font-size:16px}
.rb-nav__route{font-size:18px}
.rb-cover__foot{gap:8px}
.rb-days-badge{font-size:20px}
}
@media print{
body{background:#fff}
.rb-page{max-width:none;box-shadow:none;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.rb-day,.rb-pcard,.rb-nav,.rb-mapcard,.rb-filmphoto{break-inside:avoid}
}
"""


def _render_film(d: dict) -> str:
    name = d.get("templateName") or _TEMPLATE_NAMES["rb-film"]
    title = d["title"]
    out: list[str] = []
    add = out.append
    add("<!doctype html>")
    add("<html lang='zh-CN'>")
    add("<head>")
    add('<meta charset="utf-8">')
    add('<meta name="viewport" content="width=device-width, initial-scale=1">')
    add(f"<title>{_esc(title)} · {_esc(name)}</title>")
    add("<style>" + _FILM_CSS + "</style>")
    add("</head>")
    add('<body class="rb-theme-editorial">')
    add('<main class="rb-page">')

    # ---- cover ----
    add('<header class="rb-cover">')
    add('<div class="rb-masthead"><p>TRAVEL JOURNAL</p><p>慢旅行特辑 · THE SLOW ISSUE</p></div>')
    add('<div class="rb-double-rule" aria-hidden="true"></div>')
    add('<p class="rb-issue">THE SLOW TRAVEL ISSUE</p>')
    add(f'<h1 class="rb-title">{_esc(title)}</h1>')
    if d["dateRange"]:
        add(f'<p class="rb-date">{_esc(d["dateRange"])}</p>')
    if d["chips"]:
        add('<ul class="rb-chips">' + "".join(
            f'<li class="rb-chip"><span>{_esc(c["label"])}</span>{_esc(c["value"])}</li>'
            for c in d["chips"]
        ) + "</ul>")
    add('<figure class="rb-filmphoto">'
        '<div class="rb-sprocket" aria-hidden="true"></div>'
        f'<div class="rb-filmphoto__img rb-grain">{_art_film_terrace()}</div>'
        '<div class="rb-sprocket" aria-hidden="true"></div>'
        '<figcaption>梯田与远山 · 主视觉插画，非实景照片</figcaption></figure>')
    if d["days_label"] or d["tags"]:
        add('<div class="rb-cover__foot">')
        if d["days_label"]:
            add(f'<p class="rb-days-badge">{_esc(d["days_label"])}</p>')
        if d["tags"]:
            add('<ul class="rb-tags">' + "".join(f'<li class="rb-tag">#{_esc(t)}</li>' for t in d["tags"]) + "</ul>")
        add("</div>")
    if d["interests"]:
        add(f'<p class="rb-interests">想体验：{_esc(" · ".join(d["interests"]))}</p>')
    add("</header>")
    add('<div class="rb-body">')

    # ---- route map ----
    add('<section class="rb-sec rb-route-sec" aria-labelledby="rb-h-route">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">01</span>'
        '<h2 id="rb-h-route">路线图</h2><span class="rb-sec__en">THE ROUTE</span></div>')
    add('<p class="rb-sec__sub">把几座城，连成一条慢慢走的线。</p>')
    add('<div class="rb-mapcard">')
    add(_route_svg(d["route"]))
    add('<div class="rb-legend"><span><i class="rb-legend__dot" aria-hidden="true"></i>停留点</span>'
        '<span><i class="rb-legend__dash" aria-hidden="true"></i>建议路线</span>'
        '<span class="rb-legend__note">示意图，非等比例地图</span></div>')
    add("</div>")
    add("</section>")

    # ---- navigation ----
    add('<section class="rb-sec rb-nav-sec" aria-labelledby="rb-h-nav">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">02</span>'
        '<h2 id="rb-h-nav">导航信息</h2><span class="rb-sec__en">GETTING AROUND</span></div>')
    add('<p class="rb-sec__sub">城际交通与市内移动，出发前再确认一次。</p>')
    if d["navigation"]:
        add('<ol class="rb-navlist">')
        for nav in d["navigation"]:
            icon = _mode_icon(nav["mode"])
            add('<li class="rb-nav">')
            add(f'<span class="rb-nav__icon" aria-hidden="true">{icon}</span>')
            add('<div class="rb-nav__body">')
            add(f'<p class="rb-nav__route"><span>{_esc(nav["from"])}</span>'
                f'<span class="arr" aria-hidden="true">→</span><span>{_esc(nav["to"])}</span>'
                f'<span class="rb-nav__mode">{icon} {_esc(nav["mode"])}</span></p>')
            meta = []
            if nav["duration"]:
                meta.append(f'<span>⏱ {_esc(nav["duration"])}</span>')
            if nav["distance"]:
                meta.append(f'<span>📏 {_esc(nav["distance"])}</span>')
            if meta:
                add('<p class="rb-nav__meta">' + "".join(meta) + "</p>")
            if nav["tip"]:
                add(f'<p class="rb-nav__tip">{_esc(nav["tip"])}</p>')
            keyword = nav["to"] or nav["from"]
            href = _amap_url(keyword)
            if href:
                add(f'<p class="rb-nav__link"><a class="rb-maplink" href="{_esc(href)}" '
                    f'target="_blank" rel="noopener noreferrer">📍 在地图中查看 {_esc(keyword)}</a></p>')
            add("</div></li>")
        add("</ol>")
    else:
        add('<div class="rb-empty"><p>城际交通与市内导航请在出发前用高德 / 百度地图复核。</p>')
        href = _amap_url(d["destination"])
        if href:
            add(f'<p><a class="rb-maplink" href="{_esc(href)}" target="_blank" rel="noopener noreferrer">'
                f'📍 在地图中查看 {_esc(d["destination"])}</a></p>')
        add("</div>")
    add("</section>")

    # ---- days ----
    add('<section class="rb-sec rb-days-sec" aria-labelledby="rb-h-days">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">03</span>'
        '<h2 id="rb-h-days">每日行程</h2><span class="rb-sec__en">DAY BY DAY</span></div>')
    add('<p class="rb-sec__sub">一天一页，像翻一本慢慢写的旅行杂志。</p>')
    if d["tripDays"]:
        add('<div class="rb-days">')
        for day in d["tripDays"]:
            day_no = day["day"]
            parts = [f"第 {day_no} 天"]
            if day["date"]:
                parts.append(day["date"])
            if day["city"]:
                parts.append(day["city"])
            add(f'<section class="rb-day" id="day-{day_no}">')
            add(f'<div class="rb-day__side" aria-hidden="true"><span class="rb-day__big">{day_no:02d}</span>'
                '<span class="rb-day__label">DAY</span></div>')
            add('<div class="rb-day__main">')
            add(f'<h2>{_esc(" · ".join(parts))}</h2>')
            if day["theme"]:
                add(f'<h3>{_esc(day["theme"])}</h3>')
            if day["items"]:
                add('<ol class="rb-items">')
                for item in day["items"]:
                    icon, label = _KINDS[item["kind"]]
                    time_text = item["time"] or "—"
                    add(f'<li class="rb-item k-{item["kind"]}">')
                    add(f'<span class="rb-item__time">{_esc(time_text)}</span>')
                    add('<div class="rb-item__main"><div class="rb-item__head">'
                        f'<h4 class="rb-item__title">{_esc(item["title"])}</h4>'
                        f'<span class="rb-kind">{icon} {label}</span></div>')
                    if item["detail"]:
                        add(f'<p class="rb-item__detail">{_esc(item["detail"])}</p>')
                    add("</div></li>")
                add("</ol>")
            else:
                add('<p class="rb-empty-line">这一天暂无具体安排。</p>')
            if day["tip"]:
                add('<div class="rb-daytip"><span class="rb-daytip__label">小贴士 · NOTE</span>'
                    f'<p>{_esc(day["tip"])}</p></div>')
            add("</div></section>")
        add("</div>")
    else:
        add('<div class="rb-empty"><p>行程尚未生成，可以先补充每天的城市与安排。</p></div>')
    add("</section>")

    # ---- practical ----
    prac = d["practical"]
    add('<section class="rb-sec rb-practical-sec" aria-labelledby="rb-h-prac">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">04</span>'
        '<h2 id="rb-h-prac">实用信息</h2><span class="rb-sec__en">PRACTICAL NOTES</span></div>')
    add('<p class="rb-sec__sub">天气、预订、行李与预算，出发前逐项确认。</p>')
    add('<div class="rb-prac">')
    if prac["weather"]:
        add('<article class="rb-pcard"><h3>天气穿衣 <span class="rb-en">WEATHER</span></h3>'
            f'<p>{_esc(prac["weather"])}</p></article>')
    if prac["packing"]:
        add('<article class="rb-pcard"><h3>行李清单 <span class="rb-en">PACKING</span></h3><ul class="rb-checks">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["packing"]) + "</ul></article>")
    if prac["booking"]:
        add('<article class="rb-pcard"><h3>提前预订 <span class="rb-en">BOOKING</span></h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["booking"]) + "</ul></article>")
    if prac["tips"]:
        add('<article class="rb-pcard"><h3>避坑小贴士 <span class="rb-en">TIPS</span></h3><ul class="rb-list">'
            + "".join(f"<li>{_esc(p)}</li>" for p in prac["tips"]) + "</ul></article>")
    add('<article class="rb-pcard rb-pcard--wide"><h3>预算参考 <span class="rb-en">BUDGET</span></h3>')
    if prac["budgetNote"]:
        add(f'<p class="rb-note__lead">{_esc(prac["budgetNote"])}</p>')
    if prac["budget"]:
        add('<table class="rb-budget"><thead><tr><th>项目</th><th>说明</th><th>金额</th></tr></thead><tbody>')
        for row in prac["budget"]:
            add(f'<tr><td>{_esc(row["item"])}</td><td>{_esc(row["note"])}</td><td>{_esc(row["amount"])}</td></tr>')
        add("</tbody></table>")
    else:
        add('<div class="rb-budget-empty"><p>尚未填写预算明细。</p></div>')
    add('<p class="rb-caveat">预算为估算，以实际预订为准。</p></article>')
    if d["notes"]:
        add(f'<article class="rb-pcard rb-pcard--wide"><h3>旅行备注 <span class="rb-en">NOTE</span></h3>'
            f'<p>{_esc(d["notes"])}</p></article>')
    add("</div>")
    add("</section>")

    # ---- sources ----
    add('<section class="rb-sec rb-sources" aria-labelledby="rb-h-src">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">05</span>'
        '<h2 id="rb-h-src">信息来源与声明</h2><span class="rb-sec__en">SOURCES</span></div>')
    if d["sources"]:
        add('<ul class="rb-source-list">')
        for src in d["sources"]:
            if src["url"]:
                add(f'<li><a href="{_esc(src["url"])}" target="_blank" rel="noopener noreferrer">{_esc(src["title"])}</a></li>')
            else:
                add(f'<li>{_esc(src["title"])}</li>')
        add("</ul>")
    else:
        add('<p class="rb-src-none">本页未附外部来源链接。</p>')
    add(f'<p class="rb-disclaimer">{_esc(d["disclaimer"])}</p>')
    add(f'<div class="rb-colophon"><span>生成日期：{_esc(d["generatedAt"] or "—")}</span>'
        f'<span>模板：{_esc(name)}</span></div>')
    add("</section>")
    add(f'<footer class="rb-footer">MOVO 路书 · 可编辑 HTML · {_esc(name)}</footer>')
    add("</div>")
    add("</main>")
    add("</body>")
    add("</html>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def render_roadbook(template_id: str, data: dict) -> str:
    """Render one complete, self-contained, editable roadbook HTML document.

    Unknown / empty template ids fall back to the recommended rb-journal.
    All user supplied text is HTML-escaped; missing data degrades gracefully.
    """
    tid = _text(template_id).lower()
    if tid not in _TEMPLATE_IDS:
        tid = "rb-journal"
    prepared = _prepare(data)
    prepared["templateName"] = _TEMPLATE_NAMES[tid]
    if tid == "rb-route":
        return _render_route(prepared)
    if tid == "rb-film":
        return _render_film(prepared)
    return _render_journal(prepared)


__all__ = ["ROADBOOK_TEMPLATES", "render_roadbook"]
