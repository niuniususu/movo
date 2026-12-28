"""MinerU ZIP normalization, cloud/self-hosted providers, and dispatcher fallback."""
from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest

from app.services import document_parsing_service as parsing
from app.services.mineru_normalize import MinerUResultError, normalize_mineru_zip
from app.services.mineru_parser import MinerUError, parse_with_mineru


def _zip(entries: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return buffer.getvalue()


def _result_zip(provider: str = "mineru_api") -> bytes:
    markdown_name = "full.md" if provider == "mineru_api" else "markdown.md"
    content = [
        {"type": "text", "text": "第一页标题", "page_idx": 0, "bbox": [0, 0, 100, 100]},
        {"type": "table", "table_body": "| A | B |\n| 1 | 2 |", "page_idx": 0},
        {"type": "text", "text": "第二页正文", "page_idx": 1},
    ]
    return _zip({markdown_name: "# 标题\n\n正文段落\n\n第二页正文", "content_list.json": json.dumps(content, ensure_ascii=False)})


def test_normalize_extracts_markdown_raw_and_page_anchored_chunks():
    result = normalize_mineru_zip(_result_zip(), provider="mineru_api", model_version="vlm")
    assert result["markdown"].startswith("# 标题")
    assert result["pages"] == 2
    assert result["raw"]["parser"] == "mineru_api"
    assert result["raw"]["mineru"]["anchoredChunks"] is True
    chunks = result["raw_chunks"]
    assert chunks and {chunk["metadata"]["sourceAnchor"]["pageNo"] for chunk in chunks} == {1, 2}
    assert all(chunk["metadata"]["parser"] == "mineru_api" for chunk in chunks)
    assert all(chunk["parser"] == "mineru_api" for chunk in chunks)
    assert chunks[0]["chunkId"] == "raw_000001" and chunks[0]["ordinal"] == 0
    assert any("A | B" in chunk["text"] for chunk in chunks)


def test_normalize_accepts_v2_pages_and_markdown_only_zip():
    v2 = _zip({"markdown.md": "第一页\n\n第二页", "content_list.json": json.dumps([
        [{"type": "text", "text": "第一页"}], [{"type": "text", "text": "第二页"}],
    ], ensure_ascii=False)})
    result = normalize_mineru_zip(v2, provider="mineru_self_hosted", model_version="standard")
    assert result["pages"] == 2
    assert {chunk["metadata"]["sourceAnchor"]["pageNo"] for chunk in result["raw_chunks"]} == {1, 2}
    plain = normalize_mineru_zip(_zip({"markdown.md": "只有 Markdown 的结果"}), provider="mineru_self_hosted")
    assert plain["markdown"] == "只有 Markdown 的结果" and plain["pages"] == 0
    assert plain["raw_chunks"][0]["metadata"]["parser"] == "mineru_self_hosted"
    with pytest.raises(MinerUResultError):
        normalize_mineru_zip(b"not a zip", provider="mineru_api")
    with pytest.raises(MinerUResultError):
        normalize_mineru_zip(_zip({"images/a.png": b"x"}), provider="mineru_api")


def test_cloud_provider_uploads_polls_and_downloads_zip(tmp_path):
    archive = _result_zip("mineru_api")
    calls: list[tuple[str, str]] = []
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "POST" and request.url.path == "/api/v4/file-urls/batch":
            assert request.headers["authorization"] == "Bearer cloud-key"
            body = json.loads(request.content)
            assert body["files"][0]["name"] == "report.pdf"
            assert body["model_version"] == "vlm" and body["enable_table"] is True
            return httpx.Response(200, json={"code": 0, "data": {"batch_id": "batch-1", "file_urls": ["https://upload.test/put"]}})
        if request.method == "PUT" and str(request.url) == "https://upload.test/put":
            assert request.content == b"%PDF-test"
            return httpx.Response(200)
        if request.method == "GET" and request.url.path == "/api/v4/extract-results/batch/batch-1":
            assert request.headers["authorization"] == "Bearer cloud-key"
            polls["count"] += 1
            if polls["count"] == 1:
                return httpx.Response(200, json={"code": 0, "data": {"extract_result": [{"state": "running"}]}})
            return httpx.Response(200, json={"code": 0, "data": {"extract_result": [{"state": "done", "full_zip_url": "https://cdn.test/result.zip"}]}})
        if request.method == "GET" and str(request.url) == "https://cdn.test/result.zip":
            return httpx.Response(200, content=archive)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    file_path = tmp_path / "report.pdf"
    file_path.write_bytes(b"%PDF-test")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    parsed = parse_with_mineru(file_path, "report.pdf", provider="mineru_api", client=client,
                               config={"baseUrl": "https://mineru.test", "apiKey": "cloud-key", "modelVersion": "vlm",
                                       "language": "ch", "enableFormula": True, "enableTable": True,
                                       "pollTimeoutSeconds": 30, "pollIntervalSeconds": 0.01},
                               sleep=lambda _: None)
    assert parsed.markdown.startswith("# 标题")
    assert parsed.raw["parser"] == "mineru_api" and parsed.raw["mineru"]["batchId"] == "batch-1"
    assert {chunk["metadata"]["sourceAnchor"]["pageNo"] for chunk in parsed.raw_chunks} == {1, 2}
    assert polls["count"] == 2
    assert [method for method, _ in calls[:2]] == ["POST", "PUT"]


def test_cloud_provider_reports_missing_key_and_timeout(tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"x")
    with pytest.raises(MinerUError) as error:
        parse_with_mineru(path, "report.pdf", provider="mineru_api", config={"baseUrl": "https://mineru.test", "apiKey": ""})
    assert error.value.code == "mineru_api_not_configured"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"batch_id": "b", "file_urls": ["https://upload.test/put"]}})
        if request.method == "PUT":
            return httpx.Response(200)
        if request.url.path == "/api/v4/extract-results/batch/b":
            return httpx.Response(200, json={"code": 0, "data": {"extract_result": [{"state": "running"}]}})
        raise AssertionError(request.url)

    clock = {"now": 0.0}
    def tick(_):
        clock["now"] += 10.0
    with pytest.raises(MinerUError) as timeout:
        parse_with_mineru(path, "report.pdf", provider="mineru_api", client=httpx.Client(transport=httpx.MockTransport(handler)),
                          config={"baseUrl": "https://mineru.test", "apiKey": "key", "pollTimeoutSeconds": 1, "pollIntervalSeconds": 1},
                          sleep=tick, monotonic=lambda: clock["now"])
    assert timeout.value.code == "mineru_api_timeout"


def test_self_hosted_provider_uploads_and_polls_tasks_api(tmp_path):
    archive = _result_zip("mineru_self_hosted")
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/tasks":
            assert request.headers["authorization"] == "Bearer local-key"
            body = json.loads(request.content)
            assert body["files"] == [{"file_name": "report.pdf", "bytes": 5}]
            assert body["output_formats"] == ["default"]
            return httpx.Response(202, json={"task_id": "job-1", "status": "waiting-file", "files": [{
                "file_id": "f1", "file_name": "report.pdf", "status": "waiting-file",
                "upload": {"url": "http://mineru.local/v1/tasks/job-1/uploads/f1", "headers": {"X-Upload": "yes"}, "expires_at": 1},
            }]})
        if request.method == "PUT" and request.url.path == "/v1/tasks/job-1/uploads/f1":
            assert request.headers["x-upload"] == "yes" and request.headers["authorization"] == "Bearer local-key"
            assert request.content == b"hello"
            return httpx.Response(200, json={"task_id": "job-1", "file_id": "f1", "status": "uploaded"})
        if request.url.path == "/v1/tasks/job-1":
            polls["count"] += 1
            if polls["count"] == 1:
                return httpx.Response(200, json={"task_id": "job-1", "status": "running", "files": [{"file_id": "f1", "status": "running"}]})
            return httpx.Response(200, json={"task_id": "job-1", "status": "completed", "files": [{
                "file_id": "f1", "status": "completed", "parse": {"parser_version": "4.1.0", "tier": "standard"},
                "result_url": "http://mineru.local/v1/files/f1/content",
            }]})
        if request.url.path == "/v1/files/f1/content":
            assert request.headers["authorization"] == "Bearer local-key"
            return httpx.Response(200, content=archive)
        raise AssertionError(f"unexpected {request.method} {request.url}")

    path = tmp_path / "report.pdf"
    path.write_bytes(b"hello")
    parsed = parse_with_mineru(path, "report.pdf", provider="mineru_self_hosted", client=httpx.Client(transport=httpx.MockTransport(handler)),
                               config={"baseUrl": "http://mineru.local", "apiKey": "local-key", "tier": "standard",
                                       "pollTimeoutSeconds": 30, "pollIntervalSeconds": 0.01}, sleep=lambda _: None)
    assert parsed.markdown.startswith("# 标题")
    assert parsed.raw["parser"] == "mineru_self_hosted"
    assert parsed.raw["parserVersion"] == "4.1.0"
    assert parsed.raw["mineru"]["taskId"] == "job-1"
    assert polls["count"] == 2


def test_dispatcher_falls_back_to_docling_and_records_error(tmp_path, monkeypatch):
    path = tmp_path / "x.pdf"
    path.write_bytes(b"x")
    monkeypatch.setattr(parsing, "parse_document_docling", lambda p, f: parsing.ParsedDocument(
        markdown="docling ok", raw={"parser": "docling"}, raw_chunks=[],
    ))
    import app.services.mineru_parser as mineru
    monkeypatch.setattr(mineru, "parse_with_mineru", lambda *a, **k: (_ for _ in ()).throw(MinerUError("mineru_api_failed", "bad key")))
    settings = {"provider": "mineru_api", "fallbackEnabled": True, "mineruApi": {"baseUrl": "https://mineru.test", "apiKey": "k"}}
    result = parsing.parse_document(path, "x.pdf", parsing_settings=settings)
    assert result.markdown == "docling ok"
    assert result.raw["parserFallback"]["used"] is True
    assert result.raw["parserFallback"]["primary"] == "mineru_api"
    assert "bad key" in result.raw["parserFallback"]["primaryError"]

    settings["fallbackEnabled"] = False
    with pytest.raises(RuntimeError, match="all document parsers failed"):
        parsing.parse_document(path, "x.pdf", parsing_settings=settings)
    assert parsing._parser_plan(settings, "docling") == ["docling"]
    auto = {"provider": "auto", "fallbackEnabled": True,
            "mineruApi": {"enabled": True}, "mineruSelfHosted": {"enabled": True}}
    assert parsing._parser_plan(auto, "") == ["mineru_self_hosted", "mineru_api", "docling"]
