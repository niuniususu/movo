"""Hot-note admin APIs: settings encryption, collection flow, media access and tenant isolation."""
from __future__ import annotations

import asyncio
import io
import zipfile

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import hot_notes
from app.hot_notes.service import HotNotesService
from app.repositories.model_repository import decrypt_secret
from app.services.knowledge_storage import LocalStorageAdapter
from tests import _business_pack_db as fake_db
from tests.test_hot_notes_collection import (
    COOKIE, NOTE_ID, NOTE_ID_2, FakeCollector, _image_handler, _raw,
)

API = '/api/hot-notes'


def _db() -> dict:
    return {'social_hot_notes_settings': fake_db.Collection(), 'social_hot_notes': fake_db.Collection()}


def _client(monkeypatch, db: dict, *, collector: FakeCollector | None = None, storage=None, handler=None):
    app = FastAPI()
    app.include_router(hot_notes.router, prefix=API)
    actor = {'main_id': 'tenant-a', 'username': 'admin'}
    app.dependency_overrides[hot_notes.get_current_admin_user] = lambda: actor
    monkeypatch.setattr(hot_notes, 'get_db', lambda: db)
    if collector is not None:
        def build(current_user):
            return HotNotesService(
                db=db, main_id=str(current_user.get('main_id') or 'default'), username=str(current_user.get('username') or ''),
                collector_factory=lambda config: collector, storage=storage,
                transport=httpx.MockTransport(handler or _image_handler),
                sleep=lambda seconds: asyncio.sleep(0),
            )
        monkeypatch.setattr(hot_notes, 'build_service', build)
    return TestClient(app), actor


def _payload(**overrides) -> dict:
    data = {
        'cookie': COOKIE, 'signUrl': 'https://sign.test/sign', 'proxyUrl': '',
        'requestTimeoutSeconds': 12, 'requestDelaySeconds': 0, 'maxSearchNotes': 2,
    }
    data.update(overrides)
    return data


def _configure(client: TestClient, **overrides):
    response = client.put(f'{API}/settings', json=_payload(**overrides))
    assert response.status_code == 200, response.text
    return response.json()['settings']


def test_settings_store_cookie_encrypted_mask_it_and_allow_clear(monkeypatch):
    db = _db()
    client, _ = _client(monkeypatch, db)
    with client:
        initial = client.get(f'{API}/settings')
        assert initial.status_code == 200, initial.text
        assert initial.json()['settings'] == {
            'signUrl': '', 'proxyUrl': '', 'requestTimeoutSeconds': 15, 'requestDelaySeconds': 3.0,
            'maxSearchNotes': 10, 'cookieConfigured': False, 'cookieMasked': '', 'updatedAt': '',
        }
        saved = _configure(client, proxyUrl='http://127.0.0.1:7890/')
        assert saved['cookieConfigured'] is True and '****' in saved['cookieMasked']
        assert saved['cookieMasked'].startswith('a1=a') and saved['cookieMasked'].endswith('amma')
        assert saved['signUrl'] == 'https://sign.test/sign' and saved['proxyUrl'] == 'http://127.0.0.1:7890'
        row = db['social_hot_notes_settings'].rows[0]
        assert row['main_id'] == 'tenant-a' and row['kind'] == 'xiaohongshu'
        assert row['cookieEncrypted'] and decrypt_secret(row['cookieEncrypted']) == COOKIE
        assert COOKIE not in str(row.get('cookieMasked')) and 'web_session' not in saved.__str__()
        # Blank cookie keeps the stored encrypted value while other fields update.
        kept = _configure(client, cookie='', signUrl='https://sign2.test/api', requestDelaySeconds=1.5, maxSearchNotes=4)
        assert kept['cookieConfigured'] is True and kept['cookieMasked'] == saved['cookieMasked']
        assert kept['signUrl'] == 'https://sign2.test/api' and kept['requestDelaySeconds'] == 1.5 and kept['maxSearchNotes'] == 4
        assert decrypt_secret(db['social_hot_notes_settings'].rows[0]['cookieEncrypted']) == COOKIE
        assert len(db['social_hot_notes_settings'].rows) == 1
        cleared = _configure(client, cookie='', clearCookie=True)
        assert cleared['cookieConfigured'] is False and cleared['cookieMasked'] == ''
        assert 'cookieEncrypted' not in db['social_hot_notes_settings'].rows[0]
        # A cookie supplied alongside clearCookie is ignored.
        _configure(client, cookie=COOKIE, clearCookie=True)
        assert client.get(f'{API}/settings').json()['settings']['cookieConfigured'] is False
        # Validation rejects unsupported schemes and out-of-range values.
        assert client.put(f'{API}/settings', json=_payload(signUrl='ftp://sign.test')).status_code == 422
        assert client.put(f'{API}/settings', json=_payload(maxSearchNotes=21)).status_code == 422
        assert client.put(f'{API}/settings', json=_payload(requestDelaySeconds=61)).status_code == 422
    assert COOKIE not in str(db['social_hot_notes_settings'].rows)


def test_settings_are_separate_per_tenant(monkeypatch):
    db = _db()
    client, actor = _client(monkeypatch, db)
    with client:
        _configure(client, maxSearchNotes=3)
        actor.update(main_id='tenant-b', username='other')
        other = client.get(f'{API}/settings').json()['settings']
        assert other['cookieConfigured'] is False and other['maxSearchNotes'] == 10
        _configure(client, maxSearchNotes=1)
        actor.update(main_id='tenant-a', username='admin')
        assert client.get(f'{API}/settings').json()['settings']['maxSearchNotes'] == 3
    assert sorted(row['main_id'] for row in db['social_hot_notes_settings'].rows) == ['tenant-a', 'tenant-b']


def test_collection_endpoints_require_authentication(monkeypatch):
    db = _db()
    app = FastAPI()
    app.include_router(hot_notes.router, prefix=API)
    monkeypatch.setattr(hot_notes, 'get_db', lambda: db)
    with TestClient(app) as client:
        for method, path, body in (
            ('get', '/notes', None), ('get', '/settings', None),
            ('post', '/ingest-link', {'text': f'https://www.xiaohongshu.com/explore/{NOTE_ID}'}),
            ('post', '/search', {'keyword': 'test'}),
        ):
            response = getattr(client, method)(API + path, **({'json': body} if body else {}))
            assert response.status_code == 401 and response.json()['detail'] == 'Missing bearer token'
            bad = client.request(method.upper(), API + path, headers={'Authorization': 'Bearer not-a-token'}, **({'json': body} if body else {}))
            assert bad.status_code == 401
        assert db['social_hot_notes'].rows == [] and db['social_hot_notes_settings'].rows == []


def test_collect_link_search_media_zip_and_delete_over_http(monkeypatch, tmp_path):
    db = _db()
    storage = LocalStorageAdapter(str(tmp_path / 'storage'))
    collector = FakeCollector()
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/a.jpg'}, {'url_default': 'https://img.test/b.png'}])
    collector.note_payloads[NOTE_ID_2] = _raw(NOTE_ID_2, images=[{'url_default': 'https://img.test/b.png'}])
    client, actor = _client(monkeypatch, db, collector=collector, storage=storage)
    with client:
        _configure(client)
        shared = client.post(f'{API}/ingest-link', json={'text': f'分享 https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=shared-token&xsec_source=pc_search 复制打开'})
        assert shared.status_code == 200, shared.text
        body = shared.json()
        assert body['duplicate'] is False
        note = body['note']
        assert note['noteId'] == NOTE_ID and note['title'] == '秋冬通勤穿搭' and note['sources'] == ['link']
        assert len(note['media']) == 2 and note['downloadFailed'] == 0
        assert 'storageKey' not in shared.text and 'cookieEncrypted' not in shared.text and 'web_session' not in shared.text
        listing = client.get(f'{API}/notes?limit=10')
        assert listing.status_code == 200 and [item['id'] for item in listing.json()['items']] == [note['id']]
        detail = client.get(f'{API}/notes/{note["id"]}')
        assert detail.status_code == 200 and detail.json()['note']['description'].startswith('三套通勤搭配')
        media = client.get(f'{API}/notes/{note["id"]}/media/{note["media"][0]["id"]}')
        assert media.status_code == 200 and media.content == b'jpeg-a-123456'
        assert media.headers['content-type'].startswith('image/jpeg')
        assert media.headers['cache-control'] == 'private, max-age=300'
        failed_media = client.get(f'{API}/notes/{note["id"]}/media/failed-0')
        assert failed_media.status_code == 404 and failed_media.json()['detail']['code'] == 'media_not_found'
        downloaded = client.get(f'{API}/notes/{note["id"]}/media.zip')
        assert downloaded.status_code == 200 and downloaded.headers['content-type'] == 'application/zip'
        assert "attachment; filename*=UTF-8''" in downloaded.headers['content-disposition']
        with zipfile.ZipFile(io.BytesIO(downloaded.content)) as zf:
            assert sorted(zf.namelist()) == ['01.jpg', '02.png', 'note.json']
            assert zf.read('02.png') == b'png-b-123456'
        assert client.get(f'{API}/notes').json()['items'][0]['lastCollectedAt'] == note['lastCollectedAt']
        # Keyword discovery reuses the same service and persists a second note.
        collector.search_result = [
            {'model_type': 'note', 'id': NOTE_ID_2, 'note_card': {'note_id': NOTE_ID_2, 'display_title': '第二篇', 'xsec_token': 'tok-2'}},
            {'model_type': 'note', 'id': '64a1b2c3d4e5f60718293a4e', 'note_card': {'note_id': '64a1b2c3d4e5f60718293a4e', 'display_title': '失败篇', 'xsec_token': 'tok-3'}},
        ]
        search = client.post(f'{API}/search', json={'keyword': '通勤穿搭', 'sort': 'popular', 'noteType': 'image', 'page': 1, 'limit': 5})
        assert search.status_code == 200, search.text
        result = search.json()
        assert result['job']['requested'] == 5 and result['job']['limit'] == 2 and result['job']['searchReturned'] == 2
        assert (result['job']['collected'], result['job']['failed']) == (1, 1)
        assert result['job']['failures'][0]['code'] == 'note_not_found'
        assert result['items'][0]['keywords'] == ['通勤穿搭'] and result['items'][0]['sources'] == ['keyword']
        notes = client.get(f'{API}/notes').json()['items']
        assert len(notes) == 2 and {item['noteId'] for item in notes} == {NOTE_ID, NOTE_ID_2}
        # Re-ingesting the same note is idempotent and keeps one library row.
        again = client.post(f'{API}/ingest-link', json={'text': f'https://www.xiaohongshu.com/explore/{NOTE_ID}'})
        assert again.status_code == 200 and again.json()['duplicate'] is True
        assert again.json()['note']['id'] == note['id'] and len(client.get(f'{API}/notes').json()['items']) == 2
        # A different tenant sees no library row or bytes from tenant A.
        actor.update(main_id='tenant-b', username='other')
        assert client.get(f'{API}/notes').json()['items'] == []
        for path in (f'/notes/{note["id"]}', f'/notes/{note["id"]}/media/{note["media"][0]["id"]}', f'/notes/{note["id"]}/media.zip'):
            denied = client.get(API + path)
            assert denied.status_code == 404 and denied.json()['detail']['code'] == 'note_not_found'
        assert client.delete(f'{API}/notes/{note["id"]}').status_code == 404
        assert any(tmp_path.rglob('*.jpg')) and len(db['social_hot_notes'].rows) == 2
        actor.update(main_id='tenant-a', username='admin')
        removed = client.delete(f'{API}/notes/{note["id"]}')
        assert removed.status_code == 200 and removed.json() == {'deleted': True, 'id': note['id']}
        assert client.get(f'{API}/notes/{note["id"]}').status_code == 404
        assert client.delete(f'{API}/notes/{note["id"]}').json()['detail']['code'] == 'note_not_found'
        assert len(client.get(f'{API}/notes').json()['items']) == 1
        assert not any((tmp_path / 'storage').rglob('*.jpg'))
        assert len(collector.get_calls) == 4


def test_ingest_route_maps_bad_links_and_missing_configuration(monkeypatch):
    db = _db()
    collector = FakeCollector()
    client, _ = _client(monkeypatch, db, collector=collector, storage=LocalStorageAdapter(str(__import__('tempfile').mkdtemp())))
    with client:
        missing = client.post(f'{API}/ingest-link', json={'text': f'https://www.xiaohongshu.com/explore/{NOTE_ID}'})
        assert missing.status_code == 503 and missing.json()['detail']['code'] == 'collector_not_configured'
        _configure(client)
        for text, code in (
            ('not a link', 'invalid_share_text'),
            ('https://example.com/explore/' + NOTE_ID, 'unsupported_link'),
            ('https://www.xiaohongshu.com/user/profile/abc', 'invalid_note_link'),
        ):
            response = client.post(f'{API}/ingest-link', json={'text': text})
            assert response.status_code == 422 and response.json()['detail']['code'] == code
        assert client.post(f'{API}/ingest-link', json={'text': ''}).status_code == 422
        assert client.post(f'{API}/search', json={'keyword': ''}).status_code == 422
        assert client.post(f'{API}/search', json={'keyword': 'x', 'limit': 21}).status_code == 422
        assert client.get(f'{API}/notes/not-a-record').status_code == 404
        assert client.get(f'{API}/notes?limit=0').status_code == 422
    assert collector.get_calls == [] and db['social_hot_notes'].rows == []
