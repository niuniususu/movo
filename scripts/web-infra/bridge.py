"""Host-side infrastructure bridge for MOVO T-0104a / T-0105b (#16 / #19).

The DSH runtime host container has no direct internet access, so the
`movo-web-tools` plugin calls this small HTTP server on the Windows host
through `http://host.docker.internal:17896`.  One process, these capabilities:

    GET  /health                 service + engines
    GET  /search?q=&n=5          keyless @liustack/modsearch CLI (legacy; not exposed by the v0.2.0 plugin)
    POST /extract {url}          fetch HTML -> node extract.mjs -> webxtract 0.0.7
    POST /ocr {image_url|image_base64}
                                 image -> RapidOCR (local ONNX, no network)
    POST /doc/export {format,...}
                                 docx/pdf/xlsx/md -> scripts/web-infra/files/
    GET  /files/<filename>       download one exported file (name whitelist)
    POST /doc/read {url|path}    text from an exported file or a public URL
    POST /notify {channel,...}   webhook / feishu / wecom / dingtalk / smtp email
    GET  /sample/ocr-test.png    static OCR sample (screenshot with Chinese text)

Bridge failures come back as HTTP 200 `{ok:false, error,...}` (same convention
as the travel demo bridge) so the plugin can pass `ok:false` to the model
without throwing.  Malformed JSON / missing HTTP bodies use 400/413.

SSRF posture for /extract, /ocr, /doc/read and non-local /notify webhooks:
  * only http/https;
  * every hop of a redirect chain (max 3) is validated;
  * the hostname is resolved first and every resolved IP must be public
    (`ipaddress.is_global`); loopback, private, link-local, CGNAT, multicast,
    unspecified and reserved addresses are rejected;
  * the request is then pinned to the validated IP (Host header/SNI keep the
    original hostname), so a second DNS answer cannot redirect it internally;
  * exceptions: /ocr may fetch this bridge's own `/sample/` files, /doc/read may
    read this bridge's own `/files/` files, and /notify may POST to a receiver
    on `host.docker.internal` / `localhost` / `127.0.0.1` (local test receivers
    and same-host automations only; every other private address is rejected).

Run (on the Windows host, with the OCR venv python):
  D:\\movo-poc\\movo\\scripts\\web-infra\\.venv\\Scripts\\python.exe ^
      D:\\movo-poc\\movo\\scripts\\web-infra\\bridge.py 17896

Environment overrides:
  MOVO_WEB_INFRA_PORT        listen port (argv[1] is preferred; default 17896)
  MOVO_MODSEARCH_NODE        node executable   (default: bundled DSH node)
  MOVO_MODSEARCH_JS          modsearch main.js (default: desktop profile install)
  MOVO_SEARCH_TIMEOUT        modsearch timeout ms (default 60000)
  MOVO_CHROME_PATH           headless Chrome/Edge used for PDF printing
  MOVO_PDF_TIMEOUT           Chrome print-to-pdf timeout seconds (default 80)
  MOVO_NOTIFY_TIMEOUT        webhook delivery timeout seconds (default 15)
  MOVO_WEB_INFRA_PUBLIC_BASE base URL put in exported-file links
                             (default http://host.docker.internal:<port>)
  MOVO_WEB_INFRA_BRIDGE      informational only (used by the plugin, not here)

Python packages (all in scripts/web-infra/.venv, not committed): python-docx,
openpyxl, pypdf (optional, for reading exported PDFs), plus the OCR stack.
"""
from __future__ import annotations

import base64
import binascii
import email.message
import html
import http.client
import importlib.util
import io
import ipaddress
import json
import mimetypes
import os
import pathlib
import re
import smtplib
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_NODE = r"D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe"
DEFAULT_MODSEARCH = r"C:\Users\28680\.dsh\profiles\desktop\node_modules\@liustack\modsearch\dist\main.js"
NODE = os.environ.get("MOVO_MODSEARCH_NODE") or DEFAULT_NODE
MODSEARCH = os.environ.get("MOVO_MODSEARCH_JS") or DEFAULT_MODSEARCH
SEARCH_TIMEOUT_MS = int(os.environ.get("MOVO_SEARCH_TIMEOUT") or "60000")
SUBPROCESS_TIMEOUT_S = max(10, SEARCH_TIMEOUT_MS // 1000 + 30)
ENGINE = "keenable"
DEFAULT_RESULTS = 5
MAX_RESULTS = 10

EXTRACT_SCRIPT = os.path.join(HERE, "extract.mjs")
EXTRACT_TIMEOUT_S = float(os.environ.get("MOVO_EXTRACT_TIMEOUT") or "40")
FETCH_TIMEOUT_S = float(os.environ.get("MOVO_WEB_FETCH_TIMEOUT") or "20")
MAX_HTML_BYTES = int(os.environ.get("MOVO_WEB_MAX_HTML_BYTES") or str(4 * 1024 * 1024))
MAX_MARKDOWN_CHARS = int(os.environ.get("MOVO_WEB_MAX_MARKDOWN_CHARS") or "20000")
MAX_IMAGE_BYTES = int(os.environ.get("MOVO_OCR_MAX_IMAGE_BYTES") or str(10 * 1024 * 1024))
MAX_REQUEST_BYTES = 24 * 1024 * 1024
MAX_REDIRECTS = 3
HTML_MIMES = ("text/html", "application/xhtml+xml")
SAMPLE_PATH = os.path.join(HERE, "sample", "ocr-test.png")
SERVICE = "movo-web-infra"
SERVICE_VERSION = "0.2.0"
SELF_PORT = int(os.environ.get("MOVO_WEB_INFRA_PORT") or (sys.argv[1] if len(sys.argv) > 1 else "17896"))

# ---------------------------------------------------------------------------
# T-0105b (#19): file export / file read / notify
# ---------------------------------------------------------------------------
FILES_DIR = os.path.join(HERE, "files")
EXPORT_FORMATS = ("docx", "pdf", "xlsx", "md")
MAX_READ_CHARS = int(os.environ.get("MOVO_WEB_MAX_READ_CHARS") or "20000")
PDF_TIMEOUT_S = float(os.environ.get("MOVO_PDF_TIMEOUT") or "80")
NOTIFY_TIMEOUT_S = float(os.environ.get("MOVO_NOTIFY_TIMEOUT") or "15")
SMTP_ENV_FILE = os.path.join(HERE, "notify.env")
PUBLIC_BASE = (
    os.environ.get("MOVO_WEB_INFRA_PUBLIC_BASE") or f"http://host.docker.internal:{SELF_PORT}"
).rstrip("/")
CHROME_CANDIDATES = [
    os.environ.get("MOVO_CHROME_PATH") or "",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
NOTIFY_CHANNELS = ("webhook", "feishu", "wecom", "dingtalk", "email")
LOCAL_WEBHOOK_HOSTS = ("host.docker.internal", "localhost", "127.0.0.1", "::1", "[::1]")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_.\-\u4e00-\u9fff]*$")
FILE_MIME = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".md": "text/markdown; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.8,*/*;q=0.5",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
    "Connection": "close",
}

# ---------------------------------------------------------------------------
# OCR engine state (lazy import; importing onnxruntime takes ~1s)
# ---------------------------------------------------------------------------
OCR_AVAILABLE = False
OCR_ERROR = None
_OCR_LOCK = threading.RLock()
_OCR_ENGINE = None
_OCR_LOAD_FAILED = None


def _probe_ocr():
    """Return (available, error) without importing the heavy packages."""
    global OCR_AVAILABLE, OCR_ERROR
    missing = [m for m in ("rapidocr_onnxruntime", "numpy", "PIL") if importlib.util.find_spec(m) is None]
    if missing:
        OCR_AVAILABLE = False
        OCR_ERROR = "python packages missing in this interpreter: " + ", ".join(missing) + \
                    " (run with scripts/web-infra/.venv/Scripts/python.exe)"
    else:
        OCR_AVAILABLE = True
        OCR_ERROR = None
    return OCR_AVAILABLE, OCR_ERROR


def get_ocr_engine():
    global _OCR_ENGINE, _OCR_LOAD_FAILED, OCR_AVAILABLE, OCR_ERROR
    with _OCR_LOCK:
        if _OCR_ENGINE is not None:
            return _OCR_ENGINE
        if _OCR_LOAD_FAILED:
            raise FetchError("ocr_unavailable", _OCR_LOAD_FAILED)
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            _OCR_ENGINE = RapidOCR()
            return _OCR_ENGINE
        except Exception as exc:  # noqa: BLE001 - must not kill the server
            _OCR_LOAD_FAILED = f"{type(exc).__name__}: {exc}"
            OCR_AVAILABLE = False
            OCR_ERROR = _OCR_LOAD_FAILED
            raise FetchError("ocr_unavailable", _OCR_LOAD_FAILED)


# ---------------------------------------------------------------------------
# Search (reuses the travel-demo approach: modsearch CLI, engine greatenable)
# ---------------------------------------------------------------------------
def _decode_json_object(text):
    """Pick the first JSON object out of mixed CLI stdout (logs may precede it)."""
    start = text.find("{")
    while start >= 0:
        try:
            obj, _end = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        start = text.find("{", start + 1)
    return None


def _compact_items(data, max_results):
    items = []
    for result in data.get("results", []) or []:
        if not isinstance(result, dict):
            continue
        for it in result.get("items", []) or []:
            if not isinstance(it, dict):
                continue
            items.append({
                "title": it.get("title") or "",
                "url": it.get("url") or "",
                "snippet": (it.get("snippet") or "")[:700],
                "source": it.get("source") or "",
                "publishedAt": it.get("published_at") or it.get("publishedAt") or "",
            })
            if len(items) >= max_results:
                return items
    return items


def run_search(query, max_results=DEFAULT_RESULTS, engine=ENGINE):
    """Run one real search through the modsearch CLI. Never raises."""
    cmd = [
        NODE, MODSEARCH, "search",
        "-q", query,
        "--max-results", str(max_results),
        "--timeout", str(SEARCH_TIMEOUT_MS),
    ]
    if engine:
        cmd += ["-e", engine]
    data = None
    error = None
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=SUBPROCESS_TIMEOUT_S,
        )
        out = (proc.stdout or "").strip()
        data = _decode_json_object(out) if out else None
        if data is None:
            error = "modsearch returned no JSON: " + ((proc.stderr or out or "").strip()[:300])
        elif data.get("error"):
            error = str(data.get("error"))[:300]
        elif proc.returncode not in (0, None) and not data.get("results"):
            error = "modsearch exited %s: %s" % (proc.returncode, (proc.stderr or "").strip()[:300])
    except subprocess.TimeoutExpired:
        error = f"modsearch timeout after {SUBPROCESS_TIMEOUT_S}s"
    except Exception as exc:  # noqa: BLE001 - a broken search must not kill the bridge
        error = str(exc)[:300]

    items = _compact_items(data, max_results) if isinstance(data, dict) else []
    ok = error is None and isinstance(data, dict)
    return {
        "ok": ok,
        "query": query,
        "engine": engine,
        "items": items,
        "error": None if ok else (error or "search failed"),
    }


# ---------------------------------------------------------------------------
# Safe HTTP fetch (SSRF guarded, redirects validated hop by hop)
# ---------------------------------------------------------------------------
class FetchError(Exception):
    def __init__(self, code, detail="", extra=None):
        super().__init__(code + (": " + detail if detail else ""))
        self.code = code
        self.detail = detail
        self.extra = extra or {}


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection whose TCP peer is a pre-validated IP (Host stays the name)."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection with SNI/cert hostname = original name, TCP peer = pinned IP."""

    def __init__(self, host, port, ip, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._pinned_ip = ip

    def connect(self):
        sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _resolve_public(hostname, port):
    """Resolve a hostname once and reject anything that is not a global IP."""
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError("dns_error", f"cannot resolve {hostname}: {exc}")
    if not infos:
        raise FetchError("dns_error", f"no addresses for {hostname}")
    addresses = []
    for info in infos:
        ip = info[4][0]
        if ip not in addresses:
            addresses.append(ip)
    blocked = []
    for ip in addresses:
        try:
            addr = ipaddress.ip_address(ip.split("%", 1)[0])
        except ValueError:
            blocked.append(ip)
            continue
        if not addr.is_global or addr.is_multicast or addr.is_loopback or addr.is_link_local:
            blocked.append(ip)
    if blocked:
        raise FetchError("blocked_private_address", f"non-public address {blocked[0]} for {hostname} (SSRF guard)")
    return addresses[0]


def _is_self_sample(host, port, path):
    return (
        port == SELF_PORT
        and path.startswith("/sample/")
        and host.lower() in ("host.docker.internal", "localhost", "127.0.0.1", "::1", "[::1]")
    )


def fetch_url(url, *, accept, allow_self_sample=False, timeout=FETCH_TIMEOUT_S, max_bytes=MAX_HTML_BYTES):
    """GET a public URL. `accept` is "html", "image" or "any". Raises FetchError."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        parts = urllib.parse.urlsplit(current)
        scheme = (parts.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise FetchError("invalid_url", "only http/https URLs are allowed")
        host = parts.hostname
        if not host:
            raise FetchError("invalid_url", "missing hostname")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            raise FetchError("invalid_url", "invalid port")
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        self_sample = allow_self_sample and _is_self_sample(host, port, parts.path)
        ip = "127.0.0.1" if self_sample else _resolve_public(host, port)
        deadline = time.monotonic() + timeout
        conn = None
        try:
            try:
                if scheme == "https":
                    conn = _PinnedHTTPSConnection(host, port, ip, timeout, ssl.create_default_context())
                else:
                    conn = _PinnedHTTPConnection(host, port, ip, timeout)
                conn.request("GET", path, headers=REQUEST_HEADERS)
                resp = conn.getresponse()
            except FetchError:
                raise
            except (socket.timeout, TimeoutError):
                raise FetchError("timeout", f"fetch exceeded {timeout}s")
            except (ssl.SSLError, OSError, http.client.HTTPException) as exc:
                raise FetchError("fetch_failed", f"{type(exc).__name__}: {exc}")

            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                try:
                    resp.read(2048)
                except Exception:  # noqa: BLE001
                    pass
                if not location:
                    raise FetchError("fetch_failed", f"redirect without Location (HTTP {resp.status})")
                if hop >= MAX_REDIRECTS:
                    raise FetchError("too_many_redirects", f"more than {MAX_REDIRECTS} redirects")
                current = urllib.parse.urljoin(current, location.strip())
                continue

            if resp.status >= 400:
                raise FetchError("http_%d" % resp.status, "upstream HTTP %d" % resp.status)

            ctype = resp.getheader("Content-Type") or ""
            mime = ctype.split(";")[0].strip().lower()
            if accept == "html" and mime not in HTML_MIMES:
                raise FetchError("not_html", f"content-type {mime or 'unknown'} is not HTML",
                                 {"contentType": ctype or "unknown"})
            if accept == "image" and not mime.startswith("image/"):
                raise FetchError("not_image", f"content-type {mime or 'unknown'} is not an image",
                                 {"contentType": ctype or "unknown"})

            chunks = []
            total = 0
            truncated = False
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise FetchError("timeout", f"fetch exceeded {timeout}s")
                try:
                    if conn.sock is not None:
                        conn.sock.settimeout(max(0.05, remaining))
                    chunk = resp.read(65536)
                except (socket.timeout, TimeoutError):
                    raise FetchError("timeout", f"fetch exceeded {timeout}s")
                if not chunk:
                    break
                if total + len(chunk) > max_bytes:
                    chunks.append(chunk[: max_bytes - total])
                    truncated = True
                    break
                chunks.append(chunk)
                total += len(chunk)
            body = b"".join(chunks)
            return {
                "status": resp.status,
                "contentType": ctype,
                "body": body,
                "finalUrl": current,
                "truncated": truncated,
            }
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass
    raise FetchError("too_many_redirects", f"more than {MAX_REDIRECTS} redirects")


def decode_html(data, content_type):
    charset = None
    m = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type or "", re.I)
    if m:
        charset = m.group(1)
    if not charset:
        m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([a-zA-Z0-9_-]+)", data[:8192], re.I)
        if m:
            charset = m.group(1).decode("ascii", "ignore")
    if charset:
        try:
            return data.decode(charset, errors="replace")
        except LookupError:
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


# ---------------------------------------------------------------------------
# Extraction (node extract.mjs -> webxtract)
# ---------------------------------------------------------------------------
def run_extract(html, url):
    payload = json.dumps({"html": html, "url": url}, ensure_ascii=False).encode("utf-8")
    try:
        proc = subprocess.run(
            [NODE, EXTRACT_SCRIPT], input=payload, capture_output=True,
            timeout=EXTRACT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        raise FetchError("extract_timeout", f"extract.mjs timed out after {EXTRACT_TIMEOUT_S}s")
    except Exception as exc:  # noqa: BLE001
        raise FetchError("extract_failed", f"cannot run extract.mjs: {exc}")
    out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    data = _decode_json_object(out) if out else None
    if data is None:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()[:400]
        raise FetchError("extract_failed", f"extract.mjs returned no JSON: {err}")
    if data.get("ok") is False:
        raise FetchError("extract_failed", str(data.get("error") or "webxtract error")[:400])
    return data


def _fetch_failure(exc, url):
    if exc.code in ("not_html", "not_image"):
        out = {"ok": False, "error": exc.code, "code": exc.code, "url": url}
    else:
        out = {"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else ""),
               "code": exc.code, "url": url}
    out.update(exc.extra)
    return out


def handle_extract(payload):
    t0 = time.monotonic()
    url = str(payload.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "missing url", "code": "missing_url", "url": ""}
    try:
        fetched = fetch_url(url, accept="html")
    except FetchError as exc:
        return _fetch_failure(exc, url)

    final_url = fetched["finalUrl"]
    ctype = fetched["contentType"]
    html = decode_html(fetched["body"], ctype)
    try:
        data = run_extract(html, final_url)
    except FetchError as exc:
        return {"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else ""),
                "code": exc.code, "url": url, "finalUrl": final_url}

    md = data.get("markdown")
    if not isinstance(md, str):
        md = ""
    content_chars = len(md)
    truncated = content_chars > MAX_MARKDOWN_CHARS
    out = {
        "ok": True,
        "url": url,
        "finalUrl": final_url,
        "title": data.get("title") or "",
        "author": data.get("author") or "",
        "site": data.get("site") or "",
        "published": data.get("published") or "",
        "publishedAt": data.get("publishedAt") or "",
        "description": data.get("description") or "",
        "language": data.get("language") or "",
        "isArticle": bool(data.get("isArticle")),
        "wordCount": data.get("wordCount") if isinstance(data.get("wordCount"), (int, float)) else 0,
        "markdown": md[:MAX_MARKDOWN_CHARS],
        "truncated": truncated,
        "contentChars": content_chars,
        "extractorType": data.get("extractorType") or "",
        "ms": round((time.monotonic() - t0) * 1000),
    }
    if data.get("fallback"):
        out["fallback"] = data.get("fallback")
    if fetched.get("truncated"):
        out["sourceTruncated"] = True
    return out


# ---------------------------------------------------------------------------
# OCR (RapidOCR local, ONNX; no external calls)
# ---------------------------------------------------------------------------
def run_ocr(image_bytes):
    from PIL import Image  # type: ignore
    import numpy as np  # type: ignore

    fallback = globals().get("_OCR_LOAD_FAILED")
    if not OCR_AVAILABLE:
        raise FetchError("ocr_unavailable", OCR_ERROR or fallback or "OCR engine is not available")
    try:
        im = Image.open(io.BytesIO(image_bytes))
        im.load()
        rgb = im.convert("RGB")
        arr = np.asarray(rgb)[:, :, ::-1]  # PIL RGB -> RapidOCR's expected BGR
    except Exception as exc:  # noqa: BLE001
        raise FetchError("invalid_image", f"cannot decode image: {type(exc).__name__}: {exc}")

    with _OCR_LOCK:
        engine = get_ocr_engine()
        try:
            raw = engine(arr)
        except Exception as exc:  # noqa: BLE001
            raise FetchError("ocr_failed", f"{type(exc).__name__}: {exc}")

    # rapidocr_onnxruntime returns (result, elapse); result is None or a list of
    # [box, text, score]. Be defensive in case a future version returns the list.
    result = raw[0] if isinstance(raw, tuple) and len(raw) == 2 else raw
    lines = []
    if result is not None:
        if hasattr(result, "txts") and hasattr(result, "scores"):
            for text, score in zip(result.txts, result.scores):
                lines.append({"text": str(text), "score": round(float(score), 4)})
        else:
            for item in result:
                try:
                    text = item[1]
                    score = item[2]
                    lines.append({"text": str(text), "score": round(float(score), 4)})
                except Exception:  # noqa: BLE001 - skip malformed rows
                    continue
    text = "\n".join(line["text"] for line in lines)
    return {"text": text, "lines": lines}


def handle_ocr(payload):
    t0 = time.monotonic()
    if not OCR_AVAILABLE:
        return {"ok": False, "error": "ocr_unavailable: " + (OCR_ERROR or "OCR engine is not available"),
                "code": "ocr_unavailable"}

    image_bytes = None
    b64 = payload.get("image_base64")
    image_url = payload.get("image_url")
    if isinstance(b64, str) and b64.strip():
        s = b64.strip()
        if s.startswith("data:"):
            comma = s.find(",")
            header = s[:comma].lower() if comma > 0 else ""
            if comma < 0 or not header.startswith("data:image/"):
                return {"ok": False, "error": "invalid_image_url: image_base64 data URL must be data:image/...", "code": "invalid_base64"}
            s = s[comma + 1:]
        s = "".join(s.split())
        s += "=" * (-len(s) % 4)
        try:
            image_bytes = base64.b64decode(s, validate=True)
        except (binascii.Error, ValueError):
            return {"ok": False, "error": "invalid_base64", "code": "invalid_base64"}
        if len(image_bytes) > MAX_IMAGE_BYTES:
            return {"ok": False, "error": "image_too_large: exceeds %d bytes" % MAX_IMAGE_BYTES, "code": "image_too_large"}
    elif isinstance(image_url, str) and image_url.strip():
        url = image_url.strip()
        try:
            fetched = fetch_url(url, accept="image", allow_self_sample=True, max_bytes=MAX_IMAGE_BYTES)
        except FetchError as exc:
            return _fetch_failure(exc, url)
        if fetched.get("truncated"):
            return {"ok": False, "error": "image_too_large: exceeds %d bytes" % MAX_IMAGE_BYTES,
                    "code": "image_too_large", "url": url}
        image_bytes = fetched["body"]
    else:
        return {"ok": False, "error": "missing image_url or image_base64", "code": "missing_image"}

    if not image_bytes:
        return {"ok": False, "error": "empty image", "code": "invalid_image"}
    try:
        ocr = run_ocr(image_bytes)
    except FetchError as exc:
        return {"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else ""), "code": exc.code}
    return {
        "ok": True,
        "text": ocr["text"],
        "lines": ocr["lines"],
        "engine": "rapidocr",
        "ms": round((time.monotonic() - t0) * 1000),
    }


# ---------------------------------------------------------------------------
# T-0105b (#19): file export (docx / pdf / xlsx / md) -> scripts/web-infra/files/
# ---------------------------------------------------------------------------
def _is_local_host(host):
    return (host or "").lower() in LOCAL_WEBHOOK_HOSTS


def _safe_filename_stem(value, limit=80):
    """Turn a title/filename into a safe basename stem (no directories, no '..')."""
    s = str(value or "").strip().replace("\\", "/").split("/")[-1]
    root, ext = os.path.splitext(s)
    if ext.lower().lstrip(".") in ("docx", "pdf", "xlsx", "md", "doc", "xls", "txt", "html", "htm"):
        s = root
    s = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "-", s, flags=re.UNICODE)
    s = s.replace("..", ".").strip(" ._-")
    s = s[:limit].strip(" ._-")
    if s.lower() in (
        "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
        "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
    ):
        s = "movo-" + s
    return s


def _is_safe_filename(name):
    return (
        isinstance(name, str)
        and 0 < len(name) <= 160
        and ".." not in name
        and SAFE_FILENAME_RE.match(name) is not None
        and not name.endswith(".")
    )


def _local_files_path(name):
    """Resolve one whitelisted filename inside FILES_DIR, or raise FetchError."""
    if not _is_safe_filename(name):
        raise FetchError("invalid_filename", "filename must be a plain basename")
    root = os.path.abspath(FILES_DIR)
    path = os.path.abspath(os.path.join(root, name))
    if os.path.commonpath([root, path]) != root or os.path.dirname(path) != root:
        raise FetchError("invalid_filename", "path escapes the files directory")
    return path


def _unique_export_path(stem, ext):
    os.makedirs(FILES_DIR, exist_ok=True)
    base = stem or ("movo-" + time.strftime("%Y%m%d-%H%M%S"))
    candidate = base + "." + ext
    counter = 2
    while os.path.exists(os.path.join(FILES_DIR, candidate)):
        candidate = "%s-%d.%s" % (base, counter, ext)
        counter += 1
    return candidate


def _inline_md(text):
    t = str(text or "")
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)", lambda m: "%s (%s)" % (m.group(1), m.group(2)), t)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    return t


def _is_table_sep(line):
    s = line.strip()
    if "-" not in s or "|" not in s:
        return False
    cells = [c.strip() for c in s.strip("|").split("|")]
    return bool(cells) and all(re.match(r"^:?-{2,}:?$", c) for c in cells)


def _md_blocks(text):
    """Very small Markdown block parser: # headings, paragraphs, - lists, | tables, code fences."""
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    n = len(lines)
    i = 0
    blocks = []
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.lstrip().startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].lstrip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            if buf:
                blocks.append({"kind": "p", "text": "\n".join(buf)})
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            blocks.append({"kind": "h", "level": min(3, len(m.group(1))), "text": _inline_md(m.group(2))})
            i += 1
            continue
        if "|" in line and i + 1 < n and _is_table_sep(lines[i + 1]):
            rows = [[c.strip() for c in line.strip().strip("|").split("|")]]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append([_inline_md(c.strip()) for c in lines[i].strip().strip("|").split("|")])
                i += 1
            blocks.append({"kind": "table", "rows": rows})
            continue
        if re.match(r"^\s*([-*+]\s+){1,}", line):
            m = re.match(r"^\s*[-*+]\s+(.+)$", line)
            if m:
                blocks.append({"kind": "li", "text": _inline_md(m.group(1))})
                i += 1
                continue
        m = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        if m:
            blocks.append({"kind": "li", "text": _inline_md(m.group(1))})
            i += 1
            continue
        if re.match(r"^\s*([-*_]\s*){3,}$", line):
            i += 1
            continue
        if line.lstrip().startswith(">"):
            blocks.append({"kind": "p", "text": _inline_md(line.lstrip()[1:].strip())})
            i += 1
            continue
        buf = [line.strip()]
        i += 1
        while i < n and lines[i].strip():
            nxt = lines[i]
            if re.match(r"^(#{1,6}\s|```|\s*[-*+]\s+|\s*\d+[.)]\s+|>)", nxt):
                break
            if "|" in nxt and i + 1 < n and _is_table_sep(lines[i + 1]):
                break
            buf.append(nxt.strip())
            i += 1
        blocks.append({"kind": "p", "text": _inline_md("\n".join(buf))})
    return blocks


def _looks_like_html(text):
    head = str(text or "").lstrip()[:600].lower()
    if head.startswith(("<!doctype html", "<html", "<body")):
        return True
    return re.search(r"<(h[1-6]|p|div|table|ul|ol|section|article|main|style|body|html|head)\b", head) is not None


class _HTMLBlockParser(HTMLParser):
    """Tiny HTML -> blocks parser for bid artifacts: h1-h6, p, li, br, tables (th/td)."""

    SKIP_TAGS = ("script", "style", "noscript", "template")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.para = None
        self.skip_depth = 0
        self.in_title = False
        self.title_parts = []
        self.table = None
        self.row = None
        self.cell = None

    def _flush_para(self):
        if self.para is None:
            return
        text = re.sub(r"[ \t]+", " ", self.para.get("text", ""))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if text:
            out = {k: v for k, v in self.para.items() if k != "text"}
            out["text"] = text
            self.blocks.append(out)
        self.para = None

    def _finish_cell(self):
        if self.cell is not None and self.row is not None:
            self.row.append(self.cell)
        self.cell = None

    def _finish_row(self):
        self._finish_cell()
        if self.row is not None:
            if self.table is None:
                self.table = []
            self.table.append(self.row)
        self.row = None

    def _finish_table(self):
        self._finish_row()
        if self.table:
            rows = []
            for row in self.table:
                cells = []
                for c in row:
                    text = re.sub(r"\s+", " ", c.get("text", "")).strip()
                    cells.append({"text": text, "header": bool(c.get("header"))})
                rows.append(cells)
            if rows:
                self.blocks.append({"kind": "table", "rows": rows})
        self.table = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
            return
        if self.cell is not None:
            if tag == "br":
                self.cell["text"] += "\n"
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush_para()
            self.para = {"kind": "h", "level": min(3, int(tag[1])), "text": ""}
        elif tag in ("p", "blockquote"):
            self._flush_para()
            self.para = {"kind": "p", "text": ""}
        elif tag == "li":
            self._flush_para()
            self.para = {"kind": "li", "text": ""}
        elif tag == "br":
            if self.para is not None:
                self.para["text"] += "\n"
        elif tag == "table":
            self._flush_para()
            self.table = []
            self.row = None
        elif tag == "tr" and self.table is not None:
            self._finish_row()
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self._finish_cell()
            self.cell = {"text": "", "header": tag == "th"}

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            if self.skip_depth:
                self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
            return
        if self.cell is not None or self.row is not None or self.table is not None:
            if tag in ("td", "th"):
                self._finish_cell()
            elif tag == "tr":
                self._finish_row()
            elif tag == "table":
                self._finish_table()
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"):
            self._flush_para()

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
            return
        if self.cell is not None:
            self.cell["text"] += data
        elif self.para is not None:
            self.para["text"] += data
        elif data.strip():
            self.para = {"kind": "p", "text": data}

    def close(self):
        super().close()
        self._flush_para()
        if self.table is not None:
            self._finish_table()


def _content_blocks(content):
    """Return (blocks, html_title) from HTML or Markdown content."""
    if _looks_like_html(content):
        parser = _HTMLBlockParser()
        parser.feed(str(content))
        parser.close()
        title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
        return parser.blocks, title
    return _md_blocks(content), ""


def _cell_text(cell):
    if isinstance(cell, dict):
        return str(cell.get("text", ""))
    return str(cell if cell is not None else "")


def _build_docx(title, content):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()
    blocks, _html_title = _content_blocks(content)
    if title:
        doc.core_properties.title = str(title)
        doc.add_heading(str(title), 0)

    # Make Chinese text use a font that exists on Windows (readable in Word/WPS).
    for style_name in ("Normal", "Title", "Heading 1", "Heading 2", "Heading 3", "List Bullet"):
        try:
            style = doc.styles[style_name]
        except KeyError:
            continue
        style.font.name = "Microsoft YaHei"
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    for block in blocks:
        kind = block.get("kind")
        if kind == "h":
            text = block.get("text", "")
            if text:
                doc.add_heading(text, max(1, min(6, int(block.get("level") or 1))))
        elif kind == "p":
            if block.get("text"):
                doc.add_paragraph(block["text"])
        elif kind == "li":
            if block.get("text"):
                doc.add_paragraph(block["text"], style="List Bullet")
        elif kind == "table":
            rows = block.get("rows") or []
            if not rows:
                continue
            cols = max(len(r) for r in rows)
            if cols <= 0:
                continue
            table = doc.add_table(rows=len(rows), cols=cols)
            try:
                table.style = "Table Grid"
            except Exception:  # noqa: BLE001 - style availability differs by template
                pass
            for ri, row in enumerate(rows):
                for ci in range(cols):
                    cell = table.cell(ri, ci)
                    cell.text = _cell_text(row[ci]) if ci < len(row) else ""
                    if ri == 0:
                        for p in cell.paragraphs:
                            for run in p.runs:
                                run.bold = True
            doc.add_paragraph("")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx_cell_value(value):
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _build_xlsx(rows, sheet_name):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    if not isinstance(rows, list) or not rows:
        raise ValueError("rows is required for xlsx and must be a non-empty array")
    if isinstance(rows[0], dict):
        keys = []
        for r in rows:
            if isinstance(r, dict):
                for k in r.keys():
                    if k not in keys:
                        keys.append(k)
        matrix = [[str(k) for k in keys]]
        for r in rows:
            if isinstance(r, dict):
                matrix.append([_xlsx_cell_value(r.get(k)) for k in keys])
            else:
                matrix.append([_xlsx_cell_value(r)])
    else:
        matrix = []
        for r in rows:
            if isinstance(r, (list, tuple)):
                matrix.append([_xlsx_cell_value(v) for v in r])
            elif isinstance(r, dict):
                matrix.append([_xlsx_cell_value(v) for v in r.values()])
            else:
                matrix.append([_xlsx_cell_value(r)])
    width = max(len(row) for row in matrix) if matrix else 0
    if width <= 0:
        raise ValueError("rows must contain at least one cell")

    wb = Workbook()
    ws = wb.active
    name = str(sheet_name or "Sheet1").strip() or "Sheet1"
    name = re.sub(r"[\\/*?:\[\]]", "_", name)[:31] or "Sheet1"
    ws.title = name
    for row in matrix:
        ws.append(row)
    for c in range(1, width + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True)
        letter = get_column_letter(c)
        longest = 8
        for r in range(1, min(len(matrix), 200) + 1):
            val = ws.cell(row=r, column=c).value
            if val is not None:
                longest = max(longest, min(60, len(str(val)) + 2))
        ws.column_dimensions[letter].width = longest
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _blocks_to_html(blocks):
    out = []
    pending_li = []

    def flush_list():
        if pending_li:
            out.append("<ul>" + "".join("<li>%s</li>" % html.escape(x) for x in pending_li) + "</ul>")
            pending_li.clear()

    for b in blocks:
        kind = b.get("kind")
        if kind == "li":
            pending_li.append(_cell_text(b))
            continue
        flush_list()
        if kind == "h":
            level = max(1, min(6, int(b.get("level") or 1)))
            out.append("<h%d>%s</h%d>" % (level, html.escape(str(b.get("text", ""))), level))
        elif kind == "p":
            text = html.escape(str(b.get("text", ""))).replace("\n", "<br>")
            out.append("<p>%s</p>" % text)
        elif kind == "table":
            rows = b.get("rows") or []
            parts = ["<table>"]
            for ri, row in enumerate(rows):
                parts.append("<tr>")
                for cell in row:
                    tag = "th" if ri == 0 else "td"
                    parts.append("<%s>%s</%s>" % (tag, html.escape(_cell_text(cell)), tag))
                parts.append("</tr>")
            parts.append("</table>")
            out.append("".join(parts))
    flush_list()
    return "\n".join(out)


PDF_CSS = """
@page { size: A4; margin: 16mm 14mm; }
* { box-sizing: border-box; }
body { font-family: "Microsoft YaHei", "SimSun", "Noto Sans CJK SC", sans-serif;
       font-size: 11pt; line-height: 1.65; color: #1f2937; margin: 0; }
h1, h2, h3 { color: #111827; margin: 0.9em 0 0.4em; line-height: 1.3; page-break-after: avoid; }
h1 { font-size: 20pt; border-bottom: 2px solid #2563eb; padding-bottom: 6px; }
h2 { font-size: 15pt; border-left: 4px solid #2563eb; padding-left: 8px; }
h3 { font-size: 12.5pt; }
p { margin: 0.45em 0; }
ul { margin: 0.45em 0; padding-left: 1.4em; }
li { margin: 0.2em 0; }
table { border-collapse: collapse; width: 100%; margin: 0.7em 0; font-size: 9.5pt; page-break-inside: auto; }
th, td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; word-break: break-word; }
th { background: #eff6ff; font-weight: 700; }
tr { page-break-inside: avoid; }
img { max-width: 100%; }
"""


def _html_document_from_blocks(blocks, title):
    body = _blocks_to_html(blocks)
    page_title = html.escape(str(title or "MOVO 文档"))
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<title>%s</title><style>%s</style></head><body>%s</body></html>" % (page_title, PDF_CSS, body)
    )


def _prepare_pdf_html(content, title):
    if _looks_like_html(content):
        s = str(content)
        if "charset" not in s[:3000].lower():
            meta = "<meta charset=\"utf-8\">"
            m = re.search(r"<head[^>]*>", s, re.I)
            if m:
                s = s[: m.end()] + meta + s[m.end():]
            else:
                m2 = re.search(r"<html[^>]*>", s, re.I)
                if m2:
                    s = s[: m2.end()] + "<head>" + meta + "</head>" + s[m2.end():]
                else:
                    s = meta + s
        return s
    blocks = _md_blocks(content)
    if title:
        blocks = [{"kind": "h", "level": 1, "text": str(title)}] + blocks
    return _html_document_from_blocks(blocks, title or "MOVO 文档")


_CHROME_CACHE = {"path": None}


def _find_chrome():
    if _CHROME_CACHE["path"] is not None:
        return _CHROME_CACHE["path"]
    for candidate in CHROME_CANDIDATES:
        if candidate and os.path.isfile(candidate):
            _CHROME_CACHE["path"] = candidate
            return candidate
    _CHROME_CACHE["path"] = ""
    return ""


def _print_pdf(html_text, out_path):
    chrome = _find_chrome()
    if not chrome:
        raise FetchError("chrome_unavailable", "Chrome/Edge not found; set MOVO_CHROME_PATH")
    try:
        if os.path.exists(out_path):
            os.remove(out_path)
    except OSError:
        pass
    with tempfile.TemporaryDirectory(prefix="movo-pdf-") as td:
        src = os.path.join(td, "document.html")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(html_text)
        profile = os.path.join(td, "chrome-profile")
        os.makedirs(profile, exist_ok=True)
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--no-first-run",
            "--no-default-browser-check",
            "--metrics-recording-only",
            "--user-data-dir=" + profile,
            "--no-pdf-header-footer",
            "--print-to-pdf=" + out_path,
            pathlib.Path(src).as_uri(),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=PDF_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise FetchError("pdf_timeout", "Chrome print-to-pdf exceeded %ss" % PDF_TIMEOUT_S)
        except OSError as exc:
            raise FetchError("chrome_failed", "cannot run Chrome: %s" % exc)
        if not os.path.isfile(out_path):
            err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()[:300]
            raise FetchError("pdf_failed", "Chrome exited %s without a PDF: %s" % (proc.returncode, err))
    try:
        with open(out_path, "rb") as fh:
            head = fh.read(5)
    except OSError:
        head = b""
    if head != b"%PDF-":
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        raise FetchError("pdf_failed", "Chrome output is not a PDF")


def handle_export(payload):
    t0 = time.monotonic()
    fmt = str(payload.get("format") or "").strip().lower()
    if fmt not in EXPORT_FORMATS:
        return {"ok": False, "error": "invalid format: must be one of " + ", ".join(EXPORT_FORMATS)}
    title = str(payload.get("title") or "").strip()
    content = payload.get("content")
    if not isinstance(content, str):
        content = ""
    filename_in = payload.get("filename")

    if fmt in ("md", "docx", "pdf") and not content.strip():
        return {"ok": False, "error": "content is required for format " + fmt}
    if fmt == "xlsx" and not isinstance(payload.get("rows"), list):
        return {"ok": False, "error": "rows is required for format xlsx and must be an array"}

    stem = _safe_filename_stem(filename_in) or _safe_filename_stem(title)
    candidate = _unique_export_path(stem, fmt)
    out_path = os.path.join(FILES_DIR, candidate)
    try:
        if fmt == "md":
            with open(out_path, "w", encoding="utf-8", newline="") as fh:
                fh.write(content)
        elif fmt == "docx":
            data = _build_docx(title, content)
            with open(out_path, "wb") as fh:
                fh.write(data)
        elif fmt == "xlsx":
            data = _build_xlsx(payload.get("rows"), payload.get("sheet_name"))
            with open(out_path, "wb") as fh:
                fh.write(data)
        else:
            html_text = _prepare_pdf_html(content, title)
            _print_pdf(html_text, out_path)
    except FetchError as exc:
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        return {"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else ""), "code": exc.code}
    except ValueError as exc:
        return {"ok": False, "error": "export_failed: " + str(exc)[:300]}
    except Exception as exc:  # noqa: BLE001 - a failed export must not kill the bridge
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        return {"ok": False, "error": "export_failed: %s: %s" % (type(exc).__name__, str(exc)[:240])}

    try:
        size = os.path.getsize(out_path)
    except OSError:
        size = 0
    if size <= 0:
        return {"ok": False, "error": "export_failed: empty file"}
    return {
        "ok": True,
        "format": fmt,
        "filename": candidate,
        "bytes": size,
        "url": "%s/files/%s" % (PUBLIC_BASE, urllib.parse.quote(candidate)),
        "ms": round((time.monotonic() - t0) * 1000),
    }


# ---------------------------------------------------------------------------
# T-0105b (#19): /doc/read — text out of exported files or public URLs
# ---------------------------------------------------------------------------
def _decode_text_bytes(data, content_type=""):
    if content_type and "html" in content_type.lower():
        return decode_html(data, content_type)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def _docx_to_text(data):
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    parts = []
    for child in doc.element.body.iterchildren():
        tag = str(child.tag)
        if tag.endswith("}p"):
            text = Paragraph(child, doc).text.strip()
            if text:
                parts.append(text)
        elif tag.endswith("}tbl"):
            table = Table(child, doc)
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
    return "\n".join(parts)


def _xlsx_to_text(data):
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    try:
        for ws in wb.worksheets:
            parts.append("[" + str(ws.title) + "]")
            for row in ws.iter_rows(values_only=True):
                cells = []
                for v in row:
                    if v is None:
                        cells.append("")
                    elif hasattr(v, "isoformat"):
                        cells.append(v.isoformat())
                    else:
                        cells.append(str(v))
                if any(c.strip() for c in cells):
                    while cells and not cells[-1].strip():
                        cells.pop()
                    parts.append(" | ".join(cells))
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(parts)


def _pdf_to_text(data):
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:  # noqa: BLE001
        raise FetchError("unsupported", "reading pdf text needs the optional pypdf package")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001
                pages.append("")
        return "\n\n".join(pages).strip()
    except Exception as exc:  # noqa: BLE001
        raise FetchError("read_failed", "cannot read pdf: %s: %s" % (type(exc).__name__, str(exc)[:200]))


def _detect_format(name, data, content_type=""):
    ext = os.path.splitext(name or "")[1].lower().lstrip(".")
    if ext == "markdown":
        ext = "md"
    if ext == "htm":
        ext = "html"
    if ext in ("md", "html", "csv", "txt", "docx", "xlsx", "pdf"):
        return ext
    head = data[:8]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = zf.namelist()
                if any(n.startswith("word/") for n in names):
                    return "docx"
                if any(n.startswith("xl/") for n in names):
                    return "xlsx"
        except Exception:  # noqa: BLE001
            pass
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in ("text/html", "application/xhtml+xml"):
        return "html"
    if ct == "text/csv":
        return "csv"
    if ct == "text/markdown":
        return "md"
    if ct == "application/pdf":
        return "pdf"
    if ct.startswith("text/") or ct in ("application/json", "application/xml", "application/javascript"):
        return "txt"
    return ""


def _read_local_file(name):
    path = _local_files_path(name)
    if not os.path.isfile(path):
        raise FetchError("not_found", "file not found: " + name)
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise FetchError("not_found", "file not readable: %s" % exc)


def handle_read(payload):
    t0 = time.monotonic()
    url = str(payload.get("url") or "").strip()
    path_arg = str(payload.get("path") or "").strip()
    if not url and not path_arg:
        return {"ok": False, "error": "missing url (or path)", "code": "missing_url"}
    name = ""
    content_type = ""
    final_url = ""
    data = None
    try:
        if url:
            parts = urllib.parse.urlsplit(url)
            scheme = (parts.scheme or "").lower()
            if scheme not in ("http", "https"):
                raise FetchError("invalid_url", "only http/https URLs are allowed")
            host = parts.hostname or ""
            try:
                port = parts.port or (443 if scheme == "https" else 80)
            except ValueError:
                raise FetchError("invalid_url", "invalid port")
            if _is_local_host(host) and port == SELF_PORT and parts.path.startswith("/files/"):
                name = urllib.parse.unquote(parts.path[len("/files/"):])
                data = _read_local_file(name)
                final_url = url
            else:
                fetched = fetch_url(url, accept="any")
                data = fetched["body"]
                final_url = fetched["finalUrl"]
                content_type = fetched["contentType"]
                name = os.path.basename(urllib.parse.urlsplit(final_url).path)
        else:
            raw = path_arg.replace("\\", "/")
            if raw.startswith("/files/"):
                raw = raw[len("/files/"):]
            elif raw.startswith("files/"):
                raw = raw[len("files/"):]
            elif re.match(r"^[A-Za-z]:/", raw) or raw.startswith("/"):
                abs_path = os.path.abspath(path_arg)
                if os.path.dirname(abs_path) != os.path.abspath(FILES_DIR):
                    raise FetchError("invalid_path", "path must be a file inside scripts/web-infra/files/")
                raw = os.path.basename(abs_path)
            name = urllib.parse.unquote(raw)
            data = _read_local_file(name)
            final_url = "%s/files/%s" % (PUBLIC_BASE, urllib.parse.quote(name))
    except FetchError as exc:
        return {
            "ok": False,
            "error": exc.code + (": " + exc.detail if exc.detail else ""),
            "code": exc.code,
            **({"url": url} if url else {}),
        }
    except Exception as exc:  # noqa: BLE001 - read must never kill the bridge
        return {"ok": False, "error": "read_failed: %s: %s" % (type(exc).__name__, str(exc)[:240])}

    fmt = _detect_format(name, data, content_type)
    if not fmt:
        return {
            "ok": False,
            "error": "unsupported: cannot tell the file format for " + (name or "this resource"),
            "code": "unsupported",
        }
    try:
        if fmt in ("md", "html", "csv", "txt"):
            text = _decode_text_bytes(data, content_type if fmt == "html" else "")
        elif fmt == "docx":
            text = _docx_to_text(data)
        elif fmt == "xlsx":
            text = _xlsx_to_text(data)
        elif fmt == "pdf":
            text = _pdf_to_text(data)
        else:
            raise FetchError("unsupported", "unsupported format " + fmt)
    except FetchError as exc:
        return {"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else ""),
                "code": exc.code, "format": fmt}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "read_failed: %s: %s" % (type(exc).__name__, str(exc)[:240]), "format": fmt}

    text = text if isinstance(text, str) else str(text)
    chars = len(text)
    return {
        "ok": True,
        "text": text[:MAX_READ_CHARS],
        "chars": chars,
        "truncated": chars > MAX_READ_CHARS,
        "format": fmt,
        "url": final_url,
        "ms": round((time.monotonic() - t0) * 1000),
    }


# ---------------------------------------------------------------------------
# T-0105b (#19): /notify — webhook / feishu / wecom / dingtalk / smtp email
# ---------------------------------------------------------------------------
def _smtp_config():
    cfg = {}
    try:
        with open(SMTP_ENV_FILE, "r", encoding="utf-8-sig") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                cfg[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    for key in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "SMTP_STARTTLS"):
        value = os.environ.get(key)
        if value not in (None, ""):
            cfg[key] = value
    return cfg


def _post_json_url(url, payload):
    """POST JSON. Public hosts go through the SSRF guard; explicit local hosts are allowed."""
    parts = urllib.parse.urlsplit(url)
    scheme = (parts.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise FetchError("invalid_url", "only http/https URLs are allowed")
    host = parts.hostname
    if not host:
        raise FetchError("invalid_url", "missing hostname")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError:
        raise FetchError("invalid_url", "invalid port")
    local = _is_local_host(host)
    if local:
        ip = "127.0.0.1"
    else:
        ip = _resolve_public(host, port)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json, */*",
        "Content-Length": str(len(body)),
        "Connection": "close",
        "User-Agent": USER_AGENT,
    }
    conn = None
    try:
        if scheme == "https":
            if local:
                conn = http.client.HTTPSConnection(host if host.lower() != "host.docker.internal" else "127.0.0.1",
                                                   port, timeout=NOTIFY_TIMEOUT_S, context=ssl.create_default_context())
            else:
                conn = _PinnedHTTPSConnection(host, port, ip, NOTIFY_TIMEOUT_S, ssl.create_default_context())
        else:
            digest_host = "127.0.0.1" if host.lower() == "host.docker.internal" else host
            conn = _PinnedHTTPConnection(digest_host, port, ip, NOTIFY_TIMEOUT_S)
        conn.request("POST", path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(65536)
        return resp.status, raw
    except (socket.timeout, TimeoutError):
        raise FetchError("timeout", "notify exceeded %ss" % NOTIFY_TIMEOUT_S)
    except FetchError:
        raise
    except (ssl.SSLError, OSError, http.client.HTTPException) as exc:
        raise FetchError("notify_failed", "%s: %s" % (type(exc).__name__, str(exc)[:200]))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def _send_email_notify(payload, text):
    cfg = _smtp_config()
    if not cfg.get("SMTP_HOST"):
        return {"ok": False, "channel": "email", "delivered": False, "error": "smtp_not_configured"}
    to = str(payload.get("to") or "").strip()
    if not to:
        return {"ok": False, "channel": "email", "delivered": False, "error": "to is required for email"}
    from_addr = cfg.get("SMTP_FROM") or cfg.get("SMTP_USER")
    if not from_addr:
        return {"ok": False, "channel": "email", "delivered": False,
                "error": "smtp_not_configured: SMTP_FROM or SMTP_USER is required"}
    subject = str(payload.get("subject") or payload.get("title") or "MOVO 通知").strip() or "MOVO 通知"
    try:
        port = int(cfg.get("SMTP_PORT") or "25")
    except ValueError:
        return {"ok": False, "channel": "email", "delivered": False,
                "error": "smtp_config_error: invalid SMTP_PORT"}
    use_starttls = str(cfg.get("SMTP_STARTTLS") or "").strip().lower() in ("1", "true", "yes", "on")
    msg = email.message.EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to
    msg.set_content(text)
    server = None
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(cfg["SMTP_HOST"], port, timeout=NOTIFY_TIMEOUT_S,
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(cfg["SMTP_HOST"], port, timeout=NOTIFY_TIMEOUT_S)
            server.ehlo()
            if use_starttls:
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
        if cfg.get("SMTP_USER"):
            server.login(cfg["SMTP_USER"], cfg.get("SMTP_PASS") or "")
        server.send_message(msg)
        return {"ok": True, "channel": "email", "delivered": True, "status": 250}
    except (smtplib.SMTPException, OSError) as exc:
        return {"ok": False, "channel": "email", "delivered": False,
                "error": "smtp_failed: " + (str(exc) or type(exc).__name__)[:240]}
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:  # noqa: BLE001
                pass


def handle_notify(payload):
    t0 = time.monotonic()
    channel = str(payload.get("channel") or "").strip().lower()
    if channel not in NOTIFY_CHANNELS:
        return {"ok": False, "channel": channel, "delivered": False,
                "error": "invalid_channel: must be one of " + ", ".join(NOTIFY_CHANNELS)}
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "channel": channel, "delivered": False, "error": "text is required"}
    if channel == "email":
        return _send_email_notify(payload, text)

    webhook_url = str(payload.get("webhook_url") or "").strip()
    if not webhook_url:
        return {"ok": False, "channel": channel, "delivered": False,
                "error": "webhook_url is required for channel " + channel}
    title = str(payload.get("title") or "").strip()
    message = (title + "\n" + text) if title else text
    if channel == "webhook":
        body = {"title": title, "text": text, "source": "movo-web-tools", "ts": int(time.time() * 1000)}
    elif channel == "feishu":
        body = {"msg_type": "text", "content": {"text": message}}
    elif channel == "wecom":
        body = {"msgtype": "text", "text": {"content": message}}
    else:  # dingtalk
        body = {"msgtype": "text", "text": {"content": message}}
    try:
        status, raw = _post_json_url(webhook_url, body)
    except FetchError as exc:
        return {"ok": False, "channel": channel, "delivered": False,
                "error": exc.code + (": " + exc.detail if exc.detail else ""), "code": exc.code}
    parsed = None
    try:
        parsed = json.loads(raw.decode("utf-8", errors="replace")) if raw else None
    except ValueError:
        parsed = None

    if not (200 <= status < 300):
        return {"ok": False, "channel": channel, "delivered": False,
                "error": "upstream_http_%d" % status, "status": status}
    if channel != "webhook":
        delivered = False
        reason = "provider_response_unrecognized"
        if isinstance(parsed, dict):
            if parsed.get("ok") is True:
                delivered = True
            elif parsed.get("ok") is False:
                delivered = False
                reason = "provider_rejected"
            else:
                for key in ("errcode", "code", "StatusCode"):
                    if key in parsed:
                        delivered = str(parsed.get(key)) == "0"
                        if not delivered:
                            reason = "provider_error: " + str(
                                parsed.get("errmsg") or parsed.get("msg") or parsed.get(key)
                            )[:200]
                        break
        if not delivered:
            return {"ok": False, "channel": channel, "delivered": False,
                    "error": reason, "status": status}
    return {"ok": True, "channel": channel, "delivered": True, "status": status,
            "ms": round((time.monotonic() - t0) * 1000)}


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------
def health_payload():
    chrome = _find_chrome()
    smtp_host = _smtp_config().get("SMTP_HOST")
    return {
        "ok": True,
        "service": SERVICE,
        "version": SERVICE_VERSION,
        "port": SELF_PORT,
        "search": {"engine": ENGINE},
        "extract": {"engine": "webxtract"},
        "ocr": {"engine": "rapidocr", "available": bool(OCR_AVAILABLE),
                **({"error": OCR_ERROR} if OCR_ERROR else {})},
        "export": {
            "engine": "python-docx+openpyxl+headless-chrome",
            "formats": list(EXPORT_FORMATS),
            "chrome": bool(chrome),
            **({"chromePath": chrome} if chrome else {}),
            "files_dir": "scripts/web-infra/files",
            "pdfRead": importlib.util.find_spec("pypdf") is not None,
            "max_read_chars": MAX_READ_CHARS,
        },
        "notify": {
            "engine": "http-json+smtp",
            "channels": list(NOTIFY_CHANNELS),
            "smtp_configured": bool(smtp_host),
            "local_webhook_hosts": list(LOCAL_WEBHOOK_HOSTS),
        },
    }


class WebInfraHandler(BaseHTTPRequestHandler):
    server_version = "MovoWebInfra/1.0"

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_sample(self):
        try:
            with open(SAMPLE_PATH, "rb") as fh:
                body = fh.read()
        except OSError:
            return self._send({"ok": False, "error": "sample missing"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, name):
        try:
            path = _local_files_path(name)
        except FetchError as exc:
            return self._send({"ok": False, "error": exc.code + (": " + exc.detail if exc.detail else "")}, 400)
        if not os.path.isfile(path):
            return self._send({"ok": False, "error": "not_found"}, 404)
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            return self._send({"ok": False, "error": "not_found"}, 404)
        ext = os.path.splitext(name)[1].lower()
        ctype = FILE_MIME.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        ascii_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", name)
        if not re.sub(r"[^A-Za-z0-9]", "", os.path.splitext(ascii_name)[0]):
            ascii_name = "download" + ext
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Content-Disposition",
            'attachment; filename="%s"; filename*=UTF-8\'\'%s'
            % (ascii_name, urllib.parse.quote(name)),
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            return self._send(health_payload())
        if parsed.path.startswith("/files/"):
            return self._send_file(urllib.parse.unquote(parsed.path[len("/files/"):]))
        if parsed.path == "/sample/ocr-test.png":
            return self._send_sample()
        if parsed.path == "/search":
            qs = urllib.parse.parse_qs(parsed.query)
            query = (qs.get("q") or [""])[0].strip()
            if not query:
                return self._send({"ok": False, "error": "missing q", "query": "", "items": []}, 400)
            try:
                n = int((qs.get("n") or [str(DEFAULT_RESULTS)])[0])
            except ValueError:
                n = DEFAULT_RESULTS
            n = max(1, min(MAX_RESULTS, n))
            result = run_search(query, n)
            print(f"[web-infra] search q={query!r} n={n} ok={result['ok']} items={len(result['items'])}"
                  + (f" error={result['error']}" if result.get("error") else ""), flush=True)
            return self._send(result)
        return self._send({"ok": False, "error": "not found"}, 404)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send({"ok": False, "error": "empty body"}, 400)
            return None
        if length > MAX_REQUEST_BYTES:
            self._send({"ok": False, "error": "request body too large"}, 413)
            return None
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            self._send({"ok": False, "error": "invalid_json"}, 400)
            return None
        if not isinstance(payload, dict):
            self._send({"ok": False, "error": "invalid_json: body must be an object"}, 400)
            return None
        return payload

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path not in ("/extract", "/ocr", "/doc/export", "/doc/read", "/file/read", "/notify"):
            return self._send({"ok": False, "error": "not found"}, 404)
        payload = self._read_json()
        if payload is None:
            return
        if parsed.path == "/extract":
            result = handle_extract(payload)
            print(f"[web-infra] extract url={payload.get('url')!r} ok={result['ok']} "
                  f"chars={result.get('contentChars', 0)} ms={result.get('ms', 0)}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        elif parsed.path == "/ocr":
            result = handle_ocr(payload)
            src = "base64" if payload.get("image_base64") else payload.get("image_url")
            print(f"[web-infra] ocr src={str(src)[:120]!r} ok={result['ok']} "
                  f"lines={len(result.get('lines', []))} ms={result.get('ms', 0)}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        elif parsed.path == "/doc/export":
            try:
                result = handle_export(payload)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "error": "internal_error: %s: %s" % (type(exc).__name__, str(exc)[:240])}
            print(f"[web-infra] export format={payload.get('format')!r} ok={result['ok']} "
                  f"filename={result.get('filename', '')!r} bytes={result.get('bytes', 0)} ms={result.get('ms', 0)}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        elif parsed.path in ("/doc/read", "/file/read"):
            try:
                result = handle_read(payload)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "error": "internal_error: %s: %s" % (type(exc).__name__, str(exc)[:240])}
            print(f"[web-infra] read url={str(payload.get('url') or payload.get('path') or '')[:120]!r} "
                  f"ok={result['ok']} format={result.get('format', '')!r} chars={result.get('chars', 0)} "
                  f"ms={result.get('ms', 0)}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        else:
            try:
                result = handle_notify(payload)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "channel": str(payload.get("channel") or ""), "delivered": False,
                          "error": "internal_error: %s: %s" % (type(exc).__name__, str(exc)[:240])}
            print(f"[web-infra] notify channel={payload.get('channel')!r} ok={result['ok']} "
                  f"delivered={result.get('delivered', False)} status={result.get('status', '')}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        return self._send(result)

    def log_message(self, *args):  # keep stdout for one-line request logs only
        pass


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    available, error = _probe_ocr()
    try:
        os.makedirs(FILES_DIR, exist_ok=True)
    except OSError:
        pass
    chrome = _find_chrome()
    print(f"web-infra bridge on 0.0.0.0:{SELF_PORT} (node={NODE}, engine={ENGINE}, "
          f"extract=webxtract, ocr={'rapidocr' if available else 'unavailable: ' + str(error)}, "
          f"export=docx/pdf/xlsx/md, chrome={'yes' if chrome else 'unavailable'}, "
          f"notify=webhook/feishu/wecom/dingtalk/email)", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", SELF_PORT), WebInfraHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
