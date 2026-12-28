"""Admin parsing settings: encrypted keys, persistence, and native workbench proxy."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import parsing
from app.repositories.model_repository import decrypt_secret
from tests import _business_pack_db as fake_db


def _client():
    app = FastAPI()
    app.include_router(parsing.router, prefix="/api/parsing")
    app.dependency_overrides[parsing.get_current_admin_user] = lambda: {"main_id": "tenant-a", "username": "admin"}
    return TestClient(app)


def test_parsing_settings_encrypt_rotate_and_clear_mineru_keys(monkeypatch):
    db = {parsing.COLLECTION: fake_db.Collection()}
    monkeypatch.setattr(parsing, "get_db", lambda: db)
    with _client() as client:
        initial = client.get("/api/parsing/settings")
        assert initial.status_code == 200, initial.text
        settings = initial.json()["settings"]
        assert settings["provider"] == "docling" and settings["fallbackEnabled"] is True
        assert settings["mineruApi"]["apiKeyConfigured"] is False
        assert settings["mineruApi"]["baseUrl"] == "https://mineru.net"

        payload = {
            "provider": "mineru_api",
            "fallbackEnabled": True,
            "mineruApi": {
                "enabled": True, "baseUrl": "https://mineru.net", "apiKey": "secret-cloud-key-1234",
                "modelVersion": "vlm", "language": "ch", "ocrMode": "auto",
                "enableFormula": True, "enableTable": True, "pollTimeoutSeconds": 300,
            },
            "mineruSelfHosted": {
                "enabled": True, "baseUrl": "http://mineru.internal:8000", "apiKey": "",
                "tier": "standard", "ocrMode": "auto", "pollTimeoutSeconds": 300,
            },
            "mineruWebuiUrl": "http://mineru.internal:7860",
        }
        saved = client.put("/api/parsing/settings", json=payload)
        assert saved.status_code == 200, saved.text
        body = saved.json()["settings"]
        assert body["provider"] == "mineru_api" and body["mineruApi"]["apiKeyConfigured"] is True
        assert "secret-cloud-key-1234" not in saved.text
        assert body["mineruApi"]["apiKeyMasked"] == "secr****1234"
        assert body["mineruSelfHosted"]["baseUrl"] == "http://mineru.internal:8000"
        assert body["mineruWebuiUrl"] == "http://mineru.internal:7860"
        row = db[parsing.COLLECTION].rows[0]
        assert row["main_id"] == "tenant-a" and row["kind"] == "parsing"
        assert row["mineruApi"]["apiKeyEncrypted"] and "secret-cloud-key-1234" not in str(row)
        assert decrypt_secret(row["mineruApi"]["apiKeyEncrypted"]) == "secret-cloud-key-1234"

        # Blank key keeps the already stored encrypted value.
        payload["mineruApi"]["apiKey"] = ""
        payload["mineruApi"]["baseUrl"] = "https://mineru.example.test"
        kept = client.put("/api/parsing/settings", json=payload).json()["settings"]
        assert kept["mineruApi"]["apiKeyConfigured"] is True
        assert kept["mineruApi"]["baseUrl"] == "https://mineru.example.test"
        row = db[parsing.COLLECTION].rows[0]
        assert decrypt_secret(row["mineruApi"]["apiKeyEncrypted"]) == "secret-cloud-key-1234"

        # New key rotates; clear flag removes it.
        payload["mineruApi"]["apiKey"] = "new-cloud-key-5678"
        rotated = client.put("/api/parsing/settings", json=payload).json()["settings"]
        assert rotated["mineruApi"]["apiKeyMasked"] == "new-****5678"
        row = db[parsing.COLLECTION].rows[0]
        assert decrypt_secret(row["mineruApi"]["apiKeyEncrypted"]) == "new-cloud-key-5678"
        payload["mineruApi"]["apiKey"] = ""
        payload["mineruApi"]["clearApiKey"] = True
        cleared = client.put("/api/parsing/settings", json=payload).json()["settings"]
        assert cleared["mineruApi"]["apiKeyConfigured"] is False
        assert "apiKeyEncrypted" not in db[parsing.COLLECTION].rows[0]["mineruApi"]


def test_workbench_parse_proxies_upload_with_tenant_and_parser(monkeypatch):
    db = {parsing.COLLECTION: fake_db.Collection()}
    monkeypatch.setattr(parsing, "get_db", lambda: db)
    monkeypatch.setattr(parsing.settings, "document_processing_base_url", "http://docparser.test")
    monkeypatch.setattr(parsing.settings, "document_processing_service_token", "service-secret")
    captured = {}

    class FakeResponse:
        status_code = 200
        text = ""
        def json(self):
            return {"markdown": "# 测试", "raw": {"parser": "mineru_api"}, "rawChunks": [], "ragChunks": [],
                    "parser": "mineru_api", "markdownChars": 4}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def post(self, url, **kwargs):
            captured.update(url=url, data=kwargs.get("data"), headers=kwargs.get("headers"),
                            filename=kwargs.get("files", {}).get("file", (None,))[0])
            return FakeResponse()

    import app.api.routes.parsing as route
    monkeypatch.setattr(route.httpx, "AsyncClient", FakeAsyncClient)
    with _client() as client:
        response = client.post(
            "/api/parsing/workbench/parse",
            data={"parser": "mineru_api"},
            files={"file": ("report.pdf", b"%PDF-demo", "application/pdf")},
        )
        assert response.status_code == 200, response.text
        assert response.json()["parser"] == "mineru_api" and response.json()["markdown"] == "# 测试"
        assert captured["url"] == "http://docparser.test/api/documents/parse-upload"
        assert captured["data"] == {"parser": "mineru_api", "mainId": "tenant-a"}
        assert captured["headers"] == {"Authorization": "Bearer service-secret"}
        assert captured["filename"] == "report.pdf"
        empty = client.post("/api/parsing/workbench/parse", files={"file": ("empty.txt", b"", "text/plain")})
        assert empty.status_code == 422
