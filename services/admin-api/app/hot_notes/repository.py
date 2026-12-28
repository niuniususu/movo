"""Persistence and public serialization for collected Xiaohongshu notes."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from app.repositories.model_repository import encrypt_secret, mask_secret

SETTINGS_COLLECTION = 'social_hot_notes_settings'
NOTES_COLLECTION = 'social_hot_notes'
SETTINGS_KIND = 'xiaohongshu'

DEFAULT_LIMIT = 100


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def settings_id(main_id: str) -> str:
    return f'hot-notes-settings:{main_id}'


def settings_view(doc: dict[str, Any] | None) -> dict[str, Any]:
    data = doc if isinstance(doc, dict) else {}
    encrypted = bool(data.get('cookieEncrypted'))
    return {
        'signUrl': str(data.get('signUrl') or ''),
        'proxyUrl': str(data.get('proxyUrl') or ''),
        'requestTimeoutSeconds': int(data.get('requestTimeoutSeconds') or 15),
        'requestDelaySeconds': float(data.get('requestDelaySeconds') if data.get('requestDelaySeconds') is not None else 3),
        'maxSearchNotes': int(data.get('maxSearchNotes') or 10),
        'cookieConfigured': encrypted,
        'cookieMasked': str(data.get('cookieMasked') or '') if encrypted else '',
        'updatedAt': str(data.get('updatedAt') or ''),
    }


async def read_settings(db: Any, main_id: str) -> dict[str, Any] | None:
    return await db[SETTINGS_COLLECTION].find_one({'_id': settings_id(main_id), 'main_id': main_id})


async def write_settings(db: Any, main_id: str, payload: Any) -> dict[str, Any]:
    existing = await read_settings(db, main_id) or {}
    doc = {
        '_id': settings_id(main_id),
        'main_id': main_id,
        'kind': SETTINGS_KIND,
        'signUrl': str(payload.signUrl or '').strip(),
        'proxyUrl': str(payload.proxyUrl or '').strip(),
        'requestTimeoutSeconds': int(payload.requestTimeoutSeconds),
        'requestDelaySeconds': float(payload.requestDelaySeconds),
        'maxSearchNotes': int(payload.maxSearchNotes),
        'updatedAt': now_iso(),
    }
    cookie = str(getattr(payload, 'cookie', '') or '').strip()
    if getattr(payload, 'clearCookie', False):
        pass
    elif cookie:
        doc['cookieEncrypted'] = encrypt_secret(cookie)
        doc['cookieMasked'] = mask_secret(cookie)
    else:
        if existing.get('cookieEncrypted'):
            doc['cookieEncrypted'] = existing['cookieEncrypted']
            doc['cookieMasked'] = existing.get('cookieMasked') or ''
    if existing:
        update = {key: value for key, value in doc.items() if key != '_id'}
        if getattr(payload, 'clearCookie', False):
            await db[SETTINGS_COLLECTION].update_one(
                {'_id': doc['_id'], 'main_id': main_id},
                {'$set': update, '$unset': {'cookieEncrypted': '', 'cookieMasked': ''}},
            )
        else:
            await db[SETTINGS_COLLECTION].update_one({'_id': doc['_id'], 'main_id': main_id}, {'$set': update})
    else:
        await db[SETTINGS_COLLECTION].insert_one(doc)
    return doc


def note_record_id(main_id: str, note_id: str) -> str:
    return hashlib.sha256(f'{main_id}:xiaohongshu:{note_id}'.encode('utf-8')).hexdigest()[:24]


def media_public(record_id: str, media: dict[str, Any]) -> dict[str, Any]:
    media_id = str(media.get('id') or '')
    return {
        'id': media_id,
        'kind': str(media.get('kind') or 'image'),
        'role': str(media.get('role') or 'image'),
        'ordinal': int(media.get('ordinal') or 0),
        'mime': str(media.get('mime') or ''),
        'size': int(media.get('size') or 0),
        'sha256': str(media.get('sha256') or ''),
        'downloaded': bool(media.get('downloaded')),
        'error': str(media.get('error') or ''),
        'url': f'/api/hot-notes/notes/{record_id}/media/{media_id}' if media.get('downloaded') else '',
    }


def note_public(doc: dict[str, Any]) -> dict[str, Any]:
    record_id = str(doc.get('_id') or '')
    media = [media_public(record_id, item) for item in (doc.get('media') or []) if isinstance(item, dict)]
    return {
        'id': record_id,
        'platform': str(doc.get('platform') or 'xiaohongshu'),
        'noteId': str(doc.get('noteId') or ''),
        'sourceUrl': str(doc.get('sourceUrl') or ''),
        'title': str(doc.get('title') or ''),
        'description': str(doc.get('description') or ''),
        'noteType': str(doc.get('noteType') or 'unknown'),
        'author': doc.get('author') if isinstance(doc.get('author'), dict) else {},
        'tags': list(doc.get('tags') or []),
        'stats': doc.get('stats') if isinstance(doc.get('stats'), dict) else {},
        'rawStats': doc.get('rawStats') if isinstance(doc.get('rawStats'), dict) else {},
        'publishedAt': doc.get('publishedAt'),
        'updatedAt': doc.get('updatedAt'),
        'media': media,
        'sources': list(doc.get('sources') or []),
        'keywords': list(doc.get('keywords') or []),
        'collectedAt': doc.get('collectedAt'),
        'lastCollectedAt': doc.get('lastCollectedAt'),
        'collectedBy': str(doc.get('collectedBy') or ''),
        'downloadFailed': sum(1 for item in media if not item.get('downloaded')),
    }


async def find_note(db: Any, main_id: str, record_id: str) -> dict[str, Any] | None:
    return await db[NOTES_COLLECTION].find_one({'_id': record_id, 'main_id': main_id})


async def list_notes(db: Any, main_id: str, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
    cursor = db[NOTES_COLLECTION].find({'main_id': main_id}).sort('lastCollectedAt', -1).limit(limit)
    rows = await cursor.to_list(length=limit)
    return [note_public(row) for row in rows if isinstance(row, dict)]


async def save_note(
    db: Any,
    *,
    main_id: str,
    username: str,
    normalized: dict[str, Any],
    media: list[dict[str, Any]],
    source: str,
    keyword: str = '',
    timestamp: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    note_id = str(normalized.get('noteId') or '')
    record_id = note_record_id(main_id, note_id)
    existing = await find_note(db, main_id, record_id)
    now = timestamp or now_iso()
    data = {key: value for key, value in normalized.items() if key not in {'mediaCandidates', 'xsecToken', 'xsecSource'}}
    sources = sorted(set(list((existing or {}).get('sources') or []) + [source]))
    keywords = sorted(set(list((existing or {}).get('keywords') or []) + ([keyword] if keyword else [])))
    data.update({
        '_id': record_id,
        'main_id': main_id,
        'platform': 'xiaohongshu',
        'media': media,
        'sources': sources,
        'keywords': keywords,
        'collectedAt': (existing or {}).get('collectedAt') or now,
        'lastCollectedAt': now,
        'collectedBy': username,
    })
    if existing:
        await db[NOTES_COLLECTION].update_one(
            {'_id': record_id, 'main_id': main_id}, {'$set': data},
        )
    else:
        await db[NOTES_COLLECTION].insert_one(data)
    return note_public(data), existing


async def delete_note(db: Any, main_id: str, record_id: str) -> dict[str, Any] | None:
    existing = await find_note(db, main_id, record_id)
    if not existing:
        return None
    await db[NOTES_COLLECTION].delete_one({'_id': record_id, 'main_id': main_id})
    return existing


async def ensure_indexes(db: Any) -> None:
    try:
        await db[NOTES_COLLECTION].create_index([('main_id', 1), ('lastCollectedAt', -1)], name='hot_notes_main_recent')
        await db[NOTES_COLLECTION].create_index([('main_id', 1), ('platform', 1), ('noteId', 1)], unique=True, name='hot_notes_platform_note_unique')
        await db[SETTINGS_COLLECTION].create_index([('main_id', 1), ('kind', 1)], name='hot_notes_settings_main_kind')
    except Exception:
        pass
