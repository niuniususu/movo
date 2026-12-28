"""Normalize Xiaohongshu search and note payloads into a stable storage shape."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

PLATFORM = 'xiaohongshu'
MAX_MEDIA_ITEMS = 20


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def parse_metric(value: Any) -> int | None:
    """Parse platform display counts such as 1.2万, 3k or 1,234 into integers."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value) if math.isfinite(float(value)) and value >= 0 else None
    raw = str(value).strip().replace(',', '').replace(' ', '').replace('+', '')
    if not raw:
        return None
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)(万|亿|w|k|m)?', raw, re.I)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or '').lower()
    multiplier = {'万': 10_000, 'w': 10_000, '亿': 100_000_000, 'k': 1_000, 'm': 1_000_000}.get(unit, 1)
    return int(round(number * multiplier))


def _timestamp_iso(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', stripped):
                value = float(stripped)
            else:
                parsed = datetime.fromisoformat(stripped.replace('Z', '+00:00'))
                return parsed.astimezone(timezone.utc).isoformat()
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    seconds = number / 1000 if number > 10_000_000_000 else number
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _image_url(entry: Any) -> str:
    if isinstance(entry, str):
        url = _text(entry)
    elif isinstance(entry, dict):
        info = entry.get('info_list') or entry.get('infoList') or []
        candidate = None
        if isinstance(info, list):
            candidate = next((part.get('url') for part in info if isinstance(part, dict) and _text(part.get('url'))), None)
        if not candidate:
            for key in ('url_default', 'urlDefault', 'url_pre', 'urlPre', 'url'):
                if _text(entry.get(key)):
                    candidate = entry.get(key)
                    break
        if candidate:
            url = _text(candidate)
        else:
            trace = _text(entry.get('trace_id') or entry.get('traceId'))
            url = f'https://sns-img-qc.xhscdn.com/{trace}?imageView2/format/png' if trace else ''
    else:
        url = ''
    if not url.lower().startswith(('http://', 'https://')):
        return ''
    return url


def _cover_url(note: dict[str, Any]) -> str:
    return _image_url(note.get('cover'))


def _video_url(note: dict[str, Any]) -> str:
    video = note.get('video') if isinstance(note.get('video'), dict) else {}
    consumer = video.get('consumer') if isinstance(video.get('consumer'), dict) else {}
    key = _text(consumer.get('origin_video_key') or consumer.get('originVideoKey'))
    if key:
        return f'https://sns-video-bd.xhscdn.com/{key}'
    for key in ('url', 'url_default', 'urlDefault'):
        value = _text(video.get(key))
        if value.lower().startswith(('http://', 'https://')):
            return value
    return ''


def _note_type(note: dict[str, Any]) -> str:
    raw = _text(note.get('type') or note.get('note_type') or note.get('noteType')).lower()
    if raw in {'video', '2'} or note.get('video'):
        return 'video'
    if raw in {'normal', 'image', 'images', '1'} or note.get('image_list') or note.get('images'):
        return 'image'
    return 'unknown'


def _tags(note: dict[str, Any]) -> list[str]:
    raw_tags = note.get('tag_list') or note.get('tags') or note.get('tagList') or []
    result: list[str] = []
    if isinstance(raw_tags, list):
        for item in raw_tags:
            if isinstance(item, dict):
                name = _text(item.get('name') or item.get('title'))
            else:
                name = _text(item)
            if name and name not in result:
                result.append(name)
    return result


def _author(note: dict[str, Any]) -> dict[str, str]:
    user = note.get('user') if isinstance(note.get('user'), dict) else {}
    avatar = user.get('avatar') or user.get('image') or user.get('avatar_url') or user.get('images') or ''
    if isinstance(avatar, dict):
        avatar = avatar.get('url_default') or avatar.get('url') or avatar.get('url_pre') or ''
    return {
        'id': _text(user.get('user_id') or user.get('userId') or user.get('id')),
        'nickname': _text(user.get('nickname') or user.get('nick_name') or user.get('name')),
        'avatarUrl': _text(avatar),
    }


def media_candidates(note: dict[str, Any], note_type: str) -> list[dict[str, Any]]:
    images = note.get('image_list') or note.get('images') or note.get('imageList') or []
    urls: list[str] = []
    if isinstance(images, list):
        for image in images:
            url = _image_url(image)
            if url and url not in urls:
                urls.append(url)
    candidates: list[dict[str, Any]] = []
    if note_type == 'video':
        cover = _cover_url(note)
        if cover:
            candidates.append({'kind': 'image', 'role': 'cover', 'ordinal': 0, 'url': cover})
        video = _video_url(note)
        if video:
            candidates.append({'kind': 'video', 'role': 'video', 'ordinal': 1, 'url': video})
        return candidates[:MAX_MEDIA_ITEMS]
    if not urls:
        cover = _cover_url(note)
        if cover:
            urls.append(cover)
    for index, url in enumerate(urls[:MAX_MEDIA_ITEMS]):
        candidates.append({'kind': 'image', 'role': 'cover' if index == 0 else 'image', 'ordinal': index + 1, 'url': url})
    return candidates


def normalize_note(raw: dict[str, Any], *, note_id: str = '', source_url: str = '', xsec_token: str = '', xsec_source: str = 'pc_feed') -> dict[str, Any]:
    """Return stored note fields and private media candidates for one upstream payload."""
    note = raw if isinstance(raw, dict) else {}
    if isinstance(note.get('note_card'), dict):
        note = note['note_card']
    resolved_id = _text(note.get('note_id') or note.get('noteId') or note.get('id')) or note_id
    if not resolved_id:
        raise ValueError('note id is missing')
    description = _text(note.get('desc') or note.get('description') or note.get('content'))
    title = _text(note.get('title') or note.get('display_title') or note.get('displayTitle'))
    if not title and description:
        title = description.splitlines()[0].strip()[:120]
    note_type = _note_type(note)
    interact = note.get('interact_info') or note.get('interactInfo') or {}
    if not isinstance(interact, dict):
        interact = {}
    raw_stats = {
        'liked': interact.get('liked_count', interact.get('likedCount', interact.get('liked'))),
        'collected': interact.get('collected_count', interact.get('collectedCount', interact.get('collected'))),
        'commented': interact.get('comment_count', interact.get('commentCount', interact.get('comments'))),
        'shared': interact.get('share_count', interact.get('shareCount', interact.get('shared'))),
    }
    stats = {key: parse_metric(value) for key, value in raw_stats.items()}
    canonical = source_url or f'https://www.xiaohongshu.com/explore/{resolved_id}'
    return {
        'platform': PLATFORM,
        'noteId': resolved_id,
        'sourceUrl': canonical,
        'title': title,
        'description': description,
        'noteType': note_type,
        'author': _author(note),
        'tags': _tags(note),
        'stats': stats,
        'rawStats': {key: (None if value is None else str(value)) for key, value in raw_stats.items()},
        'publishedAt': _timestamp_iso(note.get('time') or note.get('publish_time') or note.get('publishTime')),
        'updatedAt': _timestamp_iso(note.get('last_update_time') or note.get('lastUpdateTime')),
        'xsecToken': xsec_token,
        'xsecSource': xsec_source,
        'mediaCandidates': media_candidates(note, note_type),
    }


def search_candidates(items: Any) -> list[dict[str, str]]:
    """Extract note id/token candidates from a keyword-search page."""
    result: list[dict[str, str]] = []
    if not isinstance(items, list):
        return result
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        model_type = _text(raw.get('model_type') or raw.get('modelType')).lower()
        if model_type and model_type != 'note':
            continue
        card = raw.get('note_card') or raw.get('noteCard') or raw.get('note') or raw
        if not isinstance(card, dict):
            continue
        note_id = _text(card.get('note_id') or card.get('noteId') or raw.get('id') or raw.get('note_id') or raw.get('noteId'))
        if not note_id or note_id in seen:
            continue
        seen.add(note_id)
        token = _text(card.get('xsec_token') or card.get('xsecToken') or raw.get('xsec_token') or raw.get('xsecToken'))
        title = _text(card.get('display_title') or card.get('displayTitle') or card.get('title'))
        result.append({'noteId': note_id, 'xsecToken': token, 'title': title})
    return result
