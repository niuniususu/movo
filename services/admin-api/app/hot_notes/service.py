"""Orchestration for link ingestion and keyword discovery of Xiaohongshu notes."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import zipfile
from typing import Any, Callable
from urllib.parse import quote

import httpx

from app.services.knowledge_storage import get_storage_service

from .errors import HotNotesError
from .links import BROWSER_HEADERS, resolve_xhs_target
from .normalize import normalize_note, search_candidates
from .provider import CollectorConfig, build_xhs_collector, collector_config_from_doc
from .repository import (
    delete_note as delete_note_record,
    find_note,
    list_notes as list_note_records,
    read_settings,
    save_note,
)

logger = logging.getLogger(__name__)

MIME_EXTENSIONS = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/gif': 'gif', 'image/avif': 'avif'}
FATAL_CODES = {'sign_failed', 'sign_service_unavailable', 'sign_service_rejected', 'verification_required', 'ip_blocked', 'collector_unavailable', 'invalid_collector_cookie', 'collector_not_configured'}


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_-]+', '_', str(value or '')).strip('_')
    return cleaned[:80] or 'item'


class _MediaError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class HotNotesService:
    def __init__(
        self,
        *,
        db: Any,
        main_id: str,
        username: str = '',
        collector_factory: Callable[[CollectorConfig], Any] = build_xhs_collector,
        storage: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        max_media_bytes: int = 20 * 1024 * 1024,
    ) -> None:
        self.db = db
        self.main_id = main_id
        self.username = username
        self._collector_factory = collector_factory
        self._storage = storage
        self._transport = transport
        self._sleep = sleep
        self._max_media_bytes = max_media_bytes

    @property
    def storage(self) -> Any:
        if self._storage is None:
            self._storage = get_storage_service()
        return self._storage

    def _storage_for(self, storage_type: str | None) -> Any:
        # An injected storage adapter owns every object this service writes.
        if self._storage is not None:
            return self._storage
        return get_storage_service(storage_type)

    def _http_client(self, timeout_seconds: float) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            'follow_redirects': True,
            'timeout': httpx.Timeout(max(3.0, min(float(timeout_seconds), 120.0))),
            'headers': BROWSER_HEADERS,
        }
        if self._transport is not None:
            kwargs['transport'] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def _config(self) -> CollectorConfig:
        doc = await read_settings(self.db, self.main_id)
        if not doc or not doc.get('cookieEncrypted'):
            raise HotNotesError('collector_not_configured', 'Hot-note collector is not configured.', 503)
        return collector_config_from_doc(doc)

    async def _store_media(self, client: httpx.AsyncClient, candidates: list[dict[str, Any]], note_id: str, *, download: bool) -> list[dict[str, Any]]:
        media: list[dict[str, Any]] = []
        if not download:
            return media
        for candidate in candidates:
            kind = str(candidate.get('kind') or 'image')
            ordinal = int(candidate.get('ordinal') or len(media) + 1)
            role = str(candidate.get('role') or 'image')
            if kind != 'image':
                media.append({'id': f'video-{ordinal}', 'kind': 'video', 'role': role, 'ordinal': ordinal, 'mime': 'video/mp4', 'size': 0, 'sha256': '', 'downloaded': False, 'error': 'video_not_supported'})
                continue
            url = str(candidate.get('url') or '')
            try:
                if not url.lower().startswith(('http://', 'https://')):
                    raise _MediaError('media_url_invalid')
                response = await client.get(url, headers={**BROWSER_HEADERS, 'Referer': 'https://www.xiaohongshu.com/'})
                if response.status_code >= 400:
                    raise _MediaError('media_download_failed')
                mime = (response.headers.get('content-type') or '').split(';', 1)[0].strip().lower()
                if mime not in MIME_EXTENSIONS:
                    raise _MediaError('media_type_not_supported')
                data = response.content
                if not data:
                    raise _MediaError('media_download_failed')
                if len(data) > self._max_media_bytes:
                    raise _MediaError('media_too_large')
                sha = hashlib.sha256(data).hexdigest()
                storage_key = f'hot-notes/{_safe_segment(self.main_id)}/{_safe_segment(note_id)}/{sha[:16]}.{MIME_EXTENSIONS[mime]}'
                stored = self.storage.put_file(io.BytesIO(data), storage_key)
                media.append({
                    'id': f'{sha[:16]}-{ordinal}',
                    'kind': 'image', 'role': role, 'ordinal': ordinal, 'mime': mime,
                    'size': len(data), 'sha256': sha, 'downloaded': True, 'error': '',
                    'storageType': getattr(stored, 'storage_type', getattr(self.storage, 'storage_type', 'local')),
                    'storageKey': getattr(stored, 'storage_key', storage_key),
                    'bucket': getattr(stored, 'bucket', ''),
                })
            except _MediaError as exc:
                media.append({'id': f'failed-{ordinal}', 'kind': 'image', 'role': role, 'ordinal': ordinal, 'mime': '', 'size': 0, 'sha256': '', 'downloaded': False, 'error': exc.code})
            except Exception as exc:
                logger.warning('hot-note media download failed: note=%s ordinal=%s error=%s', note_id, ordinal, type(exc).__name__)
                media.append({'id': f'failed-{ordinal}', 'kind': 'image', 'role': role, 'ordinal': ordinal, 'mime': '', 'size': 0, 'sha256': '', 'downloaded': False, 'error': 'media_download_failed'})
        return media

    async def _cleanup_old_media(self, existing: dict[str, Any] | None, media: list[dict[str, Any]]) -> None:
        if not existing:
            return
        new_keys = {item.get('storageKey') for item in media if item.get('downloaded')}
        for item in existing.get('media') or []:
            key = item.get('storageKey') if isinstance(item, dict) else None
            if not key or key in new_keys:
                continue
            try:
                self._storage_for(item.get('storageType')).delete_file(key)
            except Exception as exc:
                logger.warning('hot-note stale media cleanup failed: %s', type(exc).__name__)

    async def collect_link(self, text: str, *, download_media: bool = True) -> dict[str, Any]:
        config = await self._config()
        collector = self._collector_factory(config)
        async with self._http_client(config.timeout_seconds) as client:
            target = await resolve_xhs_target(text, client)
            try:
                raw = await asyncio.to_thread(collector.get_note, target.note_id, target.xsec_token, target.xsec_source)
                normalized = normalize_note(raw, note_id=target.note_id, source_url=target.canonical_url, xsec_token=target.xsec_token, xsec_source=target.xsec_source)
            except HotNotesError:
                raise
            except Exception as exc:
                if type(exc).__name__ in {'NeedVerifyError', 'IPBlockError', 'SignError', 'DataFetchError'}:
                    from .provider import _error_for
                    raise _error_for(exc) from exc
                raise HotNotesError('collector_error', 'Could not read note detail from Xiaohongshu.', 502) from exc
            media = await self._store_media(client, normalized.get('mediaCandidates') or [], normalized['noteId'], download=download_media)
            try:
                public, existing = await save_note(
                    self.db, main_id=self.main_id, username=self.username, normalized=normalized,
                    media=media, source='link',
                )
            except Exception as exc:
                logger.exception('hot-note persistence failed')
                raise HotNotesError('note_save_failed', 'The collected note could not be saved.', 500) from exc
            await self._cleanup_old_media(existing, media)
            return {'note': public, 'duplicate': existing is not None}

    async def collect_search(self, *, keyword: str, sort: str, note_type: str, page: int, limit: int, download_media: bool = True) -> dict[str, Any]:
        config = await self._config()
        effective_limit = max(1, min(int(limit), int(config.max_search_notes)))
        collector = self._collector_factory(config)
        try:
            raw_items = await asyncio.to_thread(
                collector.search, keyword, sort=sort, note_type=note_type, page=page, page_size=20,
            )
        except HotNotesError:
            raise
        except Exception as exc:
            raise HotNotesError('search_failed', 'Could not search Xiaohongshu notes.', 502) from exc
        candidates = search_candidates(raw_items)
        items: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        created = updated = 0
        async with self._http_client(config.timeout_seconds) as client:
            for index, candidate in enumerate(candidates[:effective_limit]):
                if index > 0:
                    await self._sleep(max(0.0, config.delay_seconds))
                note_id = candidate['noteId']
                token = candidate.get('xsecToken') or ''
                try:
                    try:
                        raw = await asyncio.to_thread(collector.get_note, note_id, token, 'pc_search')
                    except HotNotesError:
                        raise
                    except Exception as exc:
                        from .provider import _error_for
                        raise _error_for(exc) from exc
                    source_url = f'https://www.xiaohongshu.com/explore/{note_id}?xsec_token={quote(token)}&xsec_source=pc_search'
                    normalized = normalize_note(raw, note_id=note_id, source_url=source_url, xsec_token=token, xsec_source='pc_search')
                    media = await self._store_media(client, normalized.get('mediaCandidates') or [], normalized['noteId'], download=download_media)
                    public, existing = await save_note(
                        self.db, main_id=self.main_id, username=self.username, normalized=normalized,
                        media=media, source='keyword', keyword=keyword,
                    )
                    await self._cleanup_old_media(existing, media)
                    items.append(public)
                    if existing:
                        updated += 1
                    else:
                        created += 1
                except HotNotesError as exc:
                    failures.append({'noteId': note_id, 'title': candidate.get('title') or '', 'code': exc.code, 'message': exc.message})
                    if exc.code in FATAL_CODES:
                        if not items:
                            raise
                        break
                except Exception as exc:
                    logger.warning('hot-note detail skipped: note=%s error=%s', note_id, type(exc).__name__)
                    failures.append({'noteId': note_id, 'title': candidate.get('title') or '', 'code': 'collector_error', 'message': 'Could not collect this note.'})
        return {
            'job': {
                'keyword': keyword, 'sort': sort, 'noteType': note_type, 'page': page,
                'requested': int(limit), 'limit': effective_limit, 'searchReturned': len(candidates),
                'collected': len(items), 'created': created, 'updated': updated, 'failed': len(failures),
                'failures': failures[:10],
            },
            'items': items,
        }

    async def list_notes(self, limit: int = 100) -> list[dict[str, Any]]:
        return await list_note_records(self.db, self.main_id, max(1, min(int(limit), 200)))

    async def get_note(self, record_id: str) -> dict[str, Any]:
        from .repository import note_public
        return note_public(await self._note_doc(record_id))

    async def delete_note(self, record_id: str) -> dict[str, Any]:
        existing = await delete_note_record(self.db, self.main_id, record_id)
        if not existing:
            raise HotNotesError('note_not_found', 'Collected note was not found.', 404)
        await self._cleanup_old_media(existing, [])
        return {'deleted': True, 'id': record_id}

    async def _note_doc(self, record_id: str) -> dict[str, Any]:
        doc = await find_note(self.db, self.main_id, record_id)
        if not doc:
            raise HotNotesError('note_not_found', 'Collected note was not found.', 404)
        return doc

    async def media_bytes(self, record_id: str, media_id: str) -> tuple[bytes, str]:
        doc = await self._note_doc(record_id)
        item = next((m for m in (doc.get('media') or []) if isinstance(m, dict) and m.get('id') == media_id and m.get('downloaded')), None)
        if item is None:
            raise HotNotesError('media_not_found', 'Collected media was not found.', 404)
        try:
            handle = self._storage_for(item.get('storageType')).open_file(str(item.get('storageKey') or ''))
            try:
                data = handle.read()
            finally:
                handle.close()
        except HotNotesError:
            raise
        except Exception as exc:
            raise HotNotesError('media_not_found', 'Collected media could not be read.', 404) from exc
        return data, str(item.get('mime') or 'application/octet-stream')

    async def media_zip(self, record_id: str) -> tuple[bytes, str]:
        doc = await self._note_doc(record_id)
        from .repository import note_public
        public = note_public(doc)
        title = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff_-]+', '_', str(doc.get('title') or 'hot-note')).strip('_')[:50] or 'hot-note'
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zf:
            manifest = dict(public)
            manifest['media'] = [{k: v for k, v in item.items() if k not in {'url'}} for item in public['media']]
            zf.writestr('note.json', json.dumps(manifest, ensure_ascii=False, indent=2))
            for item in doc.get('media') or []:
                if not isinstance(item, dict) or not item.get('downloaded'):
                    continue
                try:
                    handle = self._storage_for(item.get('storageType')).open_file(str(item.get('storageKey') or ''))
                    try:
                        data = handle.read()
                    finally:
                        handle.close()
                except Exception as exc:
                    raise HotNotesError('media_not_found', 'Collected media could not be read.', 404) from exc
                ext = MIME_EXTENSIONS.get(str(item.get('mime') or ''), 'bin')
                zf.writestr(f'{int(item.get("ordinal") or 0):02d}.{ext}', data)
        return archive.getvalue(), f'{title}.zip'
