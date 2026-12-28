"""Admin APIs for collecting Xiaohongshu hot notes through links or keyword search."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.deps import get_current_admin_user
from app.core.db import get_db
from app.hot_notes.errors import HotNotesError
from app.hot_notes.repository import read_settings, settings_view, write_settings
from app.hot_notes.schemas import HotNotesSettingsInput, LinkIngestInput, SearchCollectInput
from app.hot_notes.service import HotNotesService

router = APIRouter()


def build_service(current_user: dict[str, Any]) -> HotNotesService:
    return HotNotesService(
        db=get_db(),
        main_id=str(current_user.get('main_id') or 'default'),
        username=str(current_user.get('username') or ''),
    )


def _main_id(current_user: dict[str, Any]) -> str:
    return str(current_user.get('main_id') or 'default')


def _raise_http(exc: HotNotesError) -> None:
    raise HTTPException(status_code=exc.status_code, detail={'code': exc.code, 'message': exc.message}) from exc


@router.get('/settings')
async def get_hot_note_settings(current_user: dict = Depends(get_current_admin_user)) -> dict[str, Any]:
    doc = await read_settings(get_db(), _main_id(current_user))
    return {'settings': settings_view(doc)}


@router.put('/settings')
async def put_hot_note_settings(
    payload: HotNotesSettingsInput,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    doc = await write_settings(get_db(), _main_id(current_user), payload)
    return {'settings': settings_view(doc)}


@router.post('/ingest-link')
async def ingest_hot_note_link(
    payload: LinkIngestInput,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    service = build_service(current_user)
    try:
        return await service.collect_link(payload.text, download_media=payload.downloadMedia)
    except HotNotesError as exc:
        _raise_http(exc)


@router.post('/search')
async def search_hot_notes(
    payload: SearchCollectInput,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    service = build_service(current_user)
    try:
        return await service.collect_search(
            keyword=payload.keyword.strip(), sort=payload.sort, note_type=payload.noteType,
            page=payload.page, limit=payload.limit, download_media=payload.downloadMedia,
        )
    except HotNotesError as exc:
        _raise_http(exc)


@router.get('/notes')
async def list_hot_notes(
    limit: int = Query(default=100, ge=1, le=200),
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    service = build_service(current_user)
    try:
        return {'items': await service.list_notes(limit=limit)}
    except HotNotesError as exc:
        _raise_http(exc)


@router.get('/notes/{record_id}')
async def get_hot_note(
    record_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    service = build_service(current_user)
    try:
        return {'note': await service.get_note(record_id)}
    except HotNotesError as exc:
        _raise_http(exc)


@router.delete('/notes/{record_id}')
async def delete_hot_note(
    record_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> dict[str, Any]:
    service = build_service(current_user)
    try:
        return await service.delete_note(record_id)
    except HotNotesError as exc:
        _raise_http(exc)


@router.get('/notes/{record_id}/media/{media_id}')
async def get_hot_note_media(
    record_id: str,
    media_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> Response:
    service = build_service(current_user)
    try:
        data, mime = await service.media_bytes(record_id, media_id)
    except HotNotesError as exc:
        _raise_http(exc)
    return Response(content=data, media_type=mime, headers={'Cache-Control': 'private, max-age=300'})


@router.get('/notes/{record_id}/media.zip')
async def download_hot_note_media_zip(
    record_id: str,
    current_user: dict = Depends(get_current_admin_user),
) -> Response:
    service = build_service(current_user)
    try:
        data, filename = await service.media_zip(record_id)
    except HotNotesError as exc:
        _raise_http(exc)
    return Response(
        content=data, media_type='application/zip',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
