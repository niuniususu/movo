"""Hot-note collection: share links, normalization, orchestration and media storage."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile

import httpx
import pytest

from app.hot_notes.errors import HotNotesError
from app.hot_notes.links import extract_share_url, parse_note_url, resolve_xhs_target
from app.hot_notes.normalize import normalize_note, parse_metric, search_candidates
from app.hot_notes.repository import read_settings, write_settings
from app.hot_notes.schemas import HotNotesSettingsInput
from app.hot_notes.service import HotNotesService
from app.services.knowledge_storage import LocalStorageAdapter
from tests import _business_pack_db as fake_db

NOTE_ID = '64a1b2c3d4e5f60718293a4b'
NOTE_ID_2 = '64a1b2c3d4e5f60718293a4c'
NOTE_ID_3 = '64a1b2c3d4e5f60718293a4d'
COOKIE = 'a1=alpha; web_session=beta; webId=gamma'


def _raw(note_id: str = NOTE_ID, *, images: list[dict] | None = None, note_type: str = 'normal') -> dict:
    return {
        'note_id': note_id,
        'display_title': '秋冬通勤穿搭',
        'desc': '三套通勤搭配，显瘦又不费力。',
        'type': note_type,
        'user': {'user_id': 'u-1', 'nickname': '搭配研究所', 'avatar': 'https://img.test/avatar.jpg'},
        'interact_info': {'liked_count': '1.2万', 'collected_count': '3456', 'comment_count': '89', 'share_count': '12'},
        'tag_list': [{'name': '通勤穿搭'}, {'name': '秋冬'}],
        'time': 1700000000000,
        'image_list': images if images is not None else [{'url_default': 'https://img.test/a.jpg'}],
    }


class FakeCollector:
    def __init__(self) -> None:
        self.config = None
        self.search_result: list = []
        self.note_payloads: dict = {}
        self.get_calls: list = []
        self.search_calls: list = []

    def search(self, keyword: str, *, sort: str, note_type: str, page: int, page_size: int) -> list:
        self.search_calls.append({'keyword': keyword, 'sort': sort, 'note_type': note_type, 'page': page, 'page_size': page_size})
        return self.search_result

    def get_note(self, note_id: str, xsec_token: str = '', xsec_source: str = 'pc_feed') -> dict:
        self.get_calls.append((note_id, xsec_token, xsec_source))
        value = self.note_payloads.get(note_id)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise HotNotesError('note_not_found', 'Xiaohongshu returned no note data.', 404)
        return value


def _db() -> dict:
    return {'social_hot_notes_settings': fake_db.Collection(), 'social_hot_notes': fake_db.Collection()}


def _settings(**overrides) -> HotNotesSettingsInput:
    values = dict(cookie=COOKIE, signUrl='https://sign.test/sign', requestTimeoutSeconds=12, requestDelaySeconds=0.5, maxSearchNotes=3)
    values.update(overrides)
    return HotNotesSettingsInput(**values)


def _seed(db: dict, *, main_id: str = 'tenant-a', **overrides) -> None:
    asyncio.run(write_settings(db, main_id, _settings(**overrides)))


def _image_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == '/a.jpg':
        return httpx.Response(200, content=b'jpeg-a-123456', headers={'content-type': 'image/jpeg'})
    if path == '/b.png':
        return httpx.Response(200, content=b'png-b-123456', headers={'content-type': 'image/png'})
    if path == '/c.webp':
        return httpx.Response(200, content=b'webp-c-123456', headers={'content-type': 'image/webp'})
    return httpx.Response(404, content=b'missing', headers={'content-type': 'text/plain'})


def _service(db: dict, collector: FakeCollector, tmp_path, *, main_id: str = 'tenant-a', handler=None, sleep=None) -> HotNotesService:
    storage = LocalStorageAdapter(str(tmp_path / 'storage'))
    return HotNotesService(
        db=db, main_id=main_id, username='admin',
        collector_factory=lambda config: collector,
        storage=storage, transport=httpx.MockTransport(handler or _image_handler),
        sleep=sleep or (lambda seconds: asyncio.sleep(0)),
    )


def test_parse_share_text_and_note_links():
    text = f'看看这篇秋冬穿搭，超实用！ https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=token-1&xsec_source=pc_search&share_id=ignored 复制后打开【小红书】查看笔记。'
    assert extract_share_url(text).startswith('https://www.xiaohongshu.com/explore/')
    target = parse_note_url(extract_share_url(text))
    assert target.note_id == NOTE_ID and target.xsec_token == 'token-1' and target.xsec_source == 'pc_search'
    assert target.canonical_url == f'https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=token-1&xsec_source=pc_search'
    discovery = parse_note_url(f'https://www.xiaohongshu.com/discovery/item/{NOTE_ID_2}?xsec_token=t2')
    assert discovery.note_id == NOTE_ID_2 and discovery.xsec_source == 'pc_feed'
    profile = parse_note_url(f'https://www.xiaohongshu.com/user/profile/abc/{NOTE_ID_3}')
    assert profile is not None and profile.note_id == NOTE_ID_3
    extra = parse_note_url(f'https://xiaohongshu.com/explore/{NOTE_ID}?xsec_source=x&xsec_token=y')
    assert extra.canonical_url == f'https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=y&xsec_source=x'
    assert parse_note_url('https://www.xiaohongshu.com/user/profile/only-user') is None
    assert parse_note_url('https://evil-xiaohongshu.com/explore/' + NOTE_ID) is None


def test_resolve_xhs_target_rejects_unsafe_and_unparseable_links():
    def no_network(request):  # pragma: no cover - should not be called
        raise AssertionError('unexpected request')

    async def resolve(text):
        async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
            return await resolve_xhs_target(text, client)

    with pytest.raises(HotNotesError) as caught:
        asyncio.run(resolve('https://evil.example/explore/' + NOTE_ID))
    assert caught.value.code == 'unsupported_link'
    with pytest.raises(HotNotesError) as caught:
        asyncio.run(resolve('https://www.xiaohongshu.com/user/profile/abc'))
    assert caught.value.code == 'invalid_note_link'
    with pytest.raises(HotNotesError) as caught:
        asyncio.run(resolve('no link here'))
    assert caught.value.code == 'invalid_share_text'


def test_resolve_xhs_target_follows_valid_short_link_redirects():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == 'xhslink.com' and request.url.path == '/a':
            return httpx.Response(302, headers={'location': f'/b?next=https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=tok&xsec_source=pc_feed'})
        if request.url.host == 'xhslink.com' and request.url.path == '/b':
            return httpx.Response(302, headers={'location': f'https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=tok&xsec_source=pc_feed'})
        raise AssertionError(f'unexpected request {request.url}')

    async def resolve():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
            return await resolve_xhs_target('分享短链 http://xhslink.com/a 复制打开', client)

    target = asyncio.run(resolve())
    assert target.note_id == NOTE_ID and target.xsec_token == 'tok' and target.original_url == 'http://xhslink.com/a'


def test_resolve_xhs_target_blocks_short_link_to_foreign_host_or_loop():
    def foreign(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={'location': 'https://evil.example/explore/' + NOTE_ID})

    async def foreign_resolve():
        async with httpx.AsyncClient(transport=httpx.MockTransport(foreign)) as client:
            return await resolve_xhs_target('https://xhslink.com/a', client)

    with pytest.raises(HotNotesError) as caught:
        asyncio.run(foreign_resolve())
    assert caught.value.code == 'unsupported_link'

    def looping(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={'location': 'https://xhslink.com/again'})

    async def loop_resolve():
        async with httpx.AsyncClient(transport=httpx.MockTransport(looping)) as client:
            return await resolve_xhs_target('https://xhslink.com/a', client)

    with pytest.raises(HotNotesError) as caught:
        asyncio.run(loop_resolve())
    assert caught.value.code == 'link_resolution_failed'


def test_resolve_xhs_target_reads_note_link_from_short_link_page():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f'<html><a href="https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=page-token">open</a></html>', headers={'content-type': 'text/html'})

    async def resolve():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await resolve_xhs_target('https://xhslink.com/page', client)

    target = asyncio.run(resolve())
    assert target.note_id == NOTE_ID and target.xsec_token == 'page-token'


def test_normalize_note_parses_metrics_media_and_dates():
    raw = _raw(images=[
        {'url_default': 'https://img.test/a-small.jpg', 'info_list': [{'url': 'https://img.test/a-large.jpg'}]},
        {'trace_id': 'trace-xyz'},
        {'url_pre': 'https://img.test/c.png'},
        {'url_pre': 'https://img.test/c.png'},
    ])
    note = normalize_note(raw, note_id=NOTE_ID, source_url='https://www.xiaohongshu.com/explore/x?xsec_token=t', xsec_token='t', xsec_source='pc_search')
    assert note['noteId'] == NOTE_ID and note['title'] == '秋冬通勤穿搭'
    assert note['author']['nickname'] == '搭配研究所' and note['author']['id'] == 'u-1'
    assert note['stats'] == {'liked': 12000, 'collected': 3456, 'commented': 89, 'shared': 12}
    assert note['rawStats']['liked'] == '1.2万' and note['tags'] == ['通勤穿搭', '秋冬']
    assert note['noteType'] == 'image'
    assert [item['url'] for item in note['mediaCandidates']] == [
        'https://img.test/a-large.jpg', 'https://sns-img-qc.xhscdn.com/trace-xyz?imageView2/format/png', 'https://img.test/c.png',
    ]
    assert [item['ordinal'] for item in note['mediaCandidates']] == [1, 2, 3]
    assert note['mediaCandidates'][0]['role'] == 'cover' and note['mediaCandidates'][1]['role'] == 'image'
    assert note['xsecToken'] == 't' and note['xsecSource'] == 'pc_search'
    assert note['publishedAt'] and note['publishedAt'].startswith('2023-11-14T')
    assert parse_metric('1.2万') == 12000 and parse_metric('3k') == 3000 and parse_metric('1,234') == 1234
    assert parse_metric('2亿') == 200000000 and parse_metric('n/a') is None and parse_metric(True) is None


def test_normalize_video_note_keeps_cover_and_marks_video_candidate():
    raw = _raw(note_type='video', images=[])
    raw['video'] = {'consumer': {'origin_video_key': 'video-key-1'}}
    raw['image_list'] = []
    raw['cover'] = {'url_default': 'https://img.test/cover.jpg'}
    note = normalize_note(raw)
    assert note['noteType'] == 'video'
    assert [(item['kind'], item['role'], item['url']) for item in note['mediaCandidates']] == [
        ('image', 'cover', 'https://img.test/cover.jpg'),
        ('video', 'video', 'https://sns-video-bd.xhscdn.com/video-key-1'),
    ]


def test_search_candidates_filters_non_notes_and_deduplicates():
    items = [
        {'model_type': 'note', 'id': NOTE_ID, 'note_card': {'display_title': '标题一', 'xsec_token': 'tok-1'}},
        {'model_type': 'note', 'note_card': {'note_id': NOTE_ID_2, 'title': '标题二', 'xsec_token': 'tok-2'}},
        {'model_type': 'note', 'note_card': {'note_id': NOTE_ID, 'title': '重复'}},
        {'model_type': 'user', 'id': 'user-1', 'note_card': {'note_id': NOTE_ID_3}},
        'bad-item',
        {'model_type': 'note', 'note_card': {'note_id': '', 'title': '无 id'}},
    ]
    assert search_candidates(items) == [
        {'noteId': NOTE_ID, 'xsecToken': 'tok-1', 'title': '标题一'},
        {'noteId': NOTE_ID_2, 'xsecToken': 'tok-2', 'title': '标题二'},
    ]
    assert search_candidates({'items': []}) == []


def test_collect_link_stores_images_and_public_note_hides_storage_keys(tmp_path):
    db = _db()
    _seed(db)
    collector = FakeCollector()
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/a.jpg'}, {'url_default': 'https://img.test/b.png'}])
    service = _service(db, collector, tmp_path)
    text = f'推荐 https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=token-1&xsec_source=pc_search 复制打开'
    result = asyncio.run(service.collect_link(text))
    note = result['note']
    assert result['duplicate'] is False
    assert collector.get_calls == [(NOTE_ID, 'token-1', 'pc_search')]
    assert note['title'] == '秋冬通勤穿搭' and note['stats']['liked'] == 12000
    assert note['sources'] == ['link'] and note['downloadFailed'] == 0
    assert len(note['media']) == 2 and all(item['downloaded'] for item in note['media'])
    assert [item['mime'] for item in note['media']] == ['image/jpeg', 'image/png']
    assert all(item['url'] == f'/api/hot-notes/notes/{note["id"]}/media/{item["id"]}' for item in note['media'])
    assert 'storageKey' not in note['media'][0] and 'bucket' not in note['media'][0]
    assert 'mediaCandidates' not in note and 'xsecToken' not in note
    stored = db['social_hot_notes'].rows[0]['media']
    assert stored[0]['storageKey'].startswith('hot-notes/tenant-a/') and stored[0]['downloaded']
    assert service.storage.exists(stored[0]['storageKey']) and service.storage.exists(stored[1]['storageKey'])
    assert stored[0]['sha256'] == hashlib.sha256(b'jpeg-a-123456').hexdigest()
    assert not any(key in json.dumps(note) for key in ('cookieEncrypted', 'storageKey', 'web_session'))


def test_collect_link_keeps_note_when_some_images_fail_and_records_reasons(tmp_path):
    db = _db()
    _seed(db)
    collector = FakeCollector()
    collector.note_payloads[NOTE_ID] = _raw(images=[
        {'url_default': 'https://img.test/a.jpg'},
        {'url_default': 'https://img.test/missing.jpg'},
        {'url_default': 'https://img.test/not-image'},
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == '/not-image':
            return httpx.Response(200, content=b'<html>not image</html>', headers={'content-type': 'text/html'})
        return _image_handler(request)

    service = _service(db, collector, tmp_path, handler=handler)
    note = asyncio.run(service.collect_link(f'https://www.xiaohongshu.com/explore/{NOTE_ID}'))['note']
    assert note['downloadFailed'] == 2 and len(note['media']) == 3
    assert [item['downloaded'] for item in note['media']] == [True, False, False]
    assert [item['error'] for item in note['media']] == ['', 'media_download_failed', 'media_type_not_supported']
    assert note['media'][1]['url'] == '' and note['media'][2]['url'] == ''
    stored = db['social_hot_notes'].rows[0]['media']
    assert 'storageKey' not in stored[1] and 'storageKey' not in stored[2]


def test_collect_link_skips_video_body_but_keeps_cover(tmp_path):
    db = _db()
    _seed(db)
    collector = FakeCollector()
    raw = _raw(note_type='video', images=[])
    raw['image_list'] = []
    raw['cover'] = {'url_default': 'https://img.test/a.jpg'}
    raw['video'] = {'consumer': {'origin_video_key': 'video-key-1'}}
    collector.note_payloads[NOTE_ID] = raw
    note = asyncio.run(_service(db, collector, tmp_path).collect_link(f'https://www.xiaohongshu.com/explore/{NOTE_ID}'))['note']
    assert note['noteType'] == 'video'
    assert [(item['kind'], item['downloaded'], item['error']) for item in note['media']] == [
        ('image', True, ''), ('video', False, 'video_not_supported'),
    ]
    assert note['media'][1]['mime'] == 'video/mp4' and note['media'][1]['url'] == ''


def test_collect_link_second_visit_is_duplicate_and_cleans_replaced_media(tmp_path):
    db = _db()
    _seed(db)
    collector = FakeCollector()
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/a.jpg'}])
    service = _service(db, collector, tmp_path)
    url = f'https://www.xiaohongshu.com/explore/{NOTE_ID}'
    first = asyncio.run(service.collect_link(url))
    first_key = db['social_hot_notes'].rows[0]['media'][0]['storageKey']
    first_time = first['note']['lastCollectedAt']
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/b.png'}])
    second = asyncio.run(service.collect_link(url))
    assert second['duplicate'] is True and second['note']['id'] == first['note']['id']
    assert second['note']['collectedAt'] == first['note']['collectedAt']
    assert second['note']['lastCollectedAt'] >= first_time
    assert len(db['social_hot_notes'].rows) == 1
    assert second['note']['sources'] == ['link']
    assert not service.storage.exists(first_key)
    new_key = db['social_hot_notes'].rows[0]['media'][0]['storageKey']
    assert new_key != first_key and service.storage.exists(new_key)


def test_search_collect_caps_limit_continues_past_detail_failure_and_reuses_notes(tmp_path):
    db = _db()
    _seed(db, maxSearchNotes=2, requestDelaySeconds=0.5)
    collector = FakeCollector()
    collector.search_result = [
        {'model_type': 'note', 'id': NOTE_ID, 'note_card': {'display_title': '一', 'xsec_token': 'tok-1'}},
        {'model_type': 'note', 'id': NOTE_ID_2, 'note_card': {'display_title': '二', 'xsec_token': 'tok-2'}},
        {'model_type': 'note', 'id': NOTE_ID_3, 'note_card': {'display_title': '三', 'xsec_token': 'tok-3'}},
        {'model_type': 'user', 'id': 'user-1', 'note_card': {'note_id': NOTE_ID_3}},
    ]
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/a.jpg'}])
    # The second candidate raises a non-fatal upstream error and is recorded, not retried.
    collector.note_payloads[NOTE_ID_2] = HotNotesError('note_not_found', 'gone', 404)
    sleeps: list = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        return asyncio.sleep(0)

    service = _service(db, collector, tmp_path, sleep=fake_sleep)
    result = asyncio.run(service.collect_search(keyword='通勤穿搭', sort='popular', note_type='image', page=1, limit=5))
    assert collector.search_calls == [{'keyword': '通勤穿搭', 'sort': 'popular', 'note_type': 'image', 'page': 1, 'page_size': 20}]
    assert sleeps == [0.5] and len(collector.get_calls) == 2
    assert collector.get_calls[0] == (NOTE_ID, 'tok-1', 'pc_search')
    job = result['job']
    assert (job['requested'], job['limit'], job['searchReturned']) == (5, 2, 3)
    assert (job['collected'], job['created'], job['updated'], job['failed']) == (1, 1, 0, 1)
    assert job['failures'][0]['noteId'] == NOTE_ID_2 and job['failures'][0]['code'] == 'note_not_found'
    note = result['items'][0]
    assert note['sources'] == ['keyword'] and note['keywords'] == ['通勤穿搭']
    assert 'xsec_source=pc_search' in note['sourceUrl'] and 'xsec_token=tok-1' in note['sourceUrl']
    # A later keyword collection of the same note updates it and merges keywords.
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/b.png'}])
    collector.search_result = [{'model_type': 'note', 'id': NOTE_ID, 'note_card': {'display_title': '一', 'xsec_token': 'tok-1'}}]
    again = asyncio.run(service.collect_search(keyword='秋冬外套', sort='latest', note_type='all', page=2, limit=1))
    assert again['job']['created'] == 0 and again['job']['updated'] == 1
    updated = again['items'][0]
    assert updated['sources'] == ['keyword']
    assert set(updated['keywords']) == {'通勤穿搭', '秋冬外套'}
    assert len(db['social_hot_notes'].rows) == 1


def test_search_collect_stops_on_fatal_after_partial_success(tmp_path):
    db = _db()
    _seed(db, maxSearchNotes=5, requestDelaySeconds=0)
    collector = FakeCollector()
    collector.search_result = [
        {'model_type': 'note', 'id': NOTE_ID, 'note_card': {'xsec_token': 'tok-1'}},
        {'model_type': 'note', 'id': NOTE_ID_2, 'note_card': {'xsec_token': 'tok-2'}},
        {'model_type': 'note', 'id': NOTE_ID_3, 'note_card': {'xsec_token': 'tok-3'}},
    ]
    collector.note_payloads[NOTE_ID] = _raw()

    class SignError(Exception):
        pass

    collector.note_payloads[NOTE_ID_2] = SignError('bad signature')
    result = asyncio.run(_service(db, collector, tmp_path).collect_search(keyword='x', sort='general', note_type='all', page=1, limit=5))
    assert result['job']['collected'] == 1 and result['job']['failed'] == 1
    assert result['job']['failures'][0]['code'] == 'sign_failed'
    assert [call[0] for call in collector.get_calls] == [NOTE_ID, NOTE_ID_2]


def test_search_collect_first_fatal_raises_and_empty_results_succeeds(tmp_path):
    db = _db()
    _seed(db, maxSearchNotes=5, requestDelaySeconds=0)
    collector = FakeCollector()
    collector.search_result = [{'model_type': 'note', 'id': NOTE_ID, 'note_card': {'xsec_token': 'tok-1'}}]

    class NeedVerifyError(Exception):
        pass

    collector.note_payloads[NOTE_ID] = NeedVerifyError('verify')
    with pytest.raises(HotNotesError) as caught:
        asyncio.run(_service(db, collector, tmp_path).collect_search(keyword='x', sort='general', note_type='all', page=1, limit=5))
    assert caught.value.code == 'verification_required' and caught.value.status_code == 502
    collector.search_result = []
    empty = asyncio.run(_service(db, collector, tmp_path).collect_search(keyword='x', sort='general', note_type='all', page=1, limit=5))
    assert empty['job']['searchReturned'] == 0 and empty['job']['collected'] == 0 and empty['items'] == []


def test_missing_settings_cookie_is_a_clear_service_error(tmp_path):
    db = _db()
    _seed(db, cookie='')
    doc = asyncio.run(read_settings(db, 'tenant-a'))
    assert 'cookieEncrypted' not in doc
    with pytest.raises(HotNotesError) as caught:
        asyncio.run(_service(db, FakeCollector(), tmp_path).collect_link(f'https://www.xiaohongshu.com/explore/{NOTE_ID}'))
    assert caught.value.code == 'collector_not_configured' and caught.value.status_code == 503


def test_zip_and_delete_note_media_with_tenant_isolation(tmp_path):
    db = _db()
    _seed(db)
    collector = FakeCollector()
    collector.note_payloads[NOTE_ID] = _raw(images=[{'url_default': 'https://img.test/a.jpg'}, {'url_default': 'https://img.test/b.png'}])
    service = _service(db, collector, tmp_path)
    note = asyncio.run(service.collect_link(f'https://www.xiaohongshu.com/explore/{NOTE_ID}'))['note']
    archive, filename = asyncio.run(service.media_zip(note['id']))
    assert filename.endswith('.zip') and '秋冬通勤穿搭' in filename
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        names = sorted(zf.namelist())
        assert names == ['01.jpg', '02.png', 'note.json']
        manifest = json.loads(zf.read('note.json'))
        assert manifest['noteId'] == NOTE_ID and manifest['media'][0]['downloaded'] is True
        assert 'storageKey' not in json.dumps(manifest) and 'url' not in manifest['media'][0]
        assert zf.read('01.jpg') == b'jpeg-a-123456'
    data, mime = asyncio.run(service.media_bytes(note['id'], note['media'][0]['id']))
    assert data == b'jpeg-a-123456' and mime == 'image/jpeg'
    # Another tenant can neither list, read, delete nor package the note.
    other = _service(db, collector, tmp_path, main_id='tenant-b')
    assert asyncio.run(other.list_notes()) == []
    for action in (lambda: other.media_bytes(note['id'], note['media'][0]['id']), lambda: other.media_zip(note['id']), lambda: other.delete_note(note['id'])):
        with pytest.raises(HotNotesError) as caught:
            asyncio.run(action())
        assert caught.value.code == 'note_not_found' and caught.value.status_code == 404
    deleted = asyncio.run(service.delete_note(note['id']))
    assert deleted == {'deleted': True, 'id': note['id']}
    assert db['social_hot_notes'].rows == []
    assert not any((tmp_path / 'storage').rglob('*.jpg')) and not any((tmp_path / 'storage').rglob('*.png'))
    with pytest.raises(HotNotesError) as caught:
        asyncio.run(service.delete_note(note['id']))
    assert caught.value.code == 'note_not_found'
