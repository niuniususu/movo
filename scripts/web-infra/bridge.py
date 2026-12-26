"""Host-side web infrastructure bridge for MOVO T-0104a (GitHub #16).

The DSH runtime host container has no direct internet access, so the
`movo-web-tools` plugin calls this small stdlib HTTP server on the Windows host
through `http://host.docker.internal:17896`.  One process, three capabilities:

    GET  /health                 service + engines
    GET  /search?q=&n=5          keyless @liustack/modsearch CLI (engine: keenable)
    POST /extract {url}          fetch HTML -> node extract.mjs -> webxtract 0.0.7
    POST /ocr {image_url|image_base64}
                                 image -> RapidOCR (local ONNX, no network)
    GET  /sample/ocr-test.png    static OCR sample (screenshot with Chinese text)

Search failures come back as HTTP 200 `{ok:false, error}` (same convention as
the travel demo bridge) so the plugin can pass `ok:false` to the model
without throwing.  `/extract` and `/ocr` also answer with JSON on failure.

SSRF posture for /extract and /ocr:
  * only http/https;
  * every hop of a redirect chain (max 3) is validated;
  * the hostname is resolved first and every resolved IP must be public
    (`ipaddress.is_global`); loopback, private, link-local, CGNAT, multicast,
    unspecified and reserved addresses are rejected;
  * the request is then pinned to the validated IP (Host header/SNI keep the
    original hostname), so a second DNS answer cannot redirect it internally;
  * the only exception is /ocr fetching this bridge's own `/sample/` files via
    `host.docker.internal:<this port>` / `localhost:<this port>`.

Run (on the Windows host, with the OCR venv python):
  D:\\movo-poc\\movo\\scripts\\web-infra\\.venv\\Scripts\\python.exe ^
      D:\\movo-poc\\movo\\scripts\\web-infra\\bridge.py 17896

Environment overrides:
  MOVO_WEB_INFRA_PORT        listen port (argv[1] is preferred; default 17896)
  MOVO_MODSEARCH_NODE        node executable   (default: bundled DSH node)
  MOVO_MODSEARCH_JS          modsearch main.js (default: desktop profile install)
  MOVO_SEARCH_TIMEOUT        modsearch timeout ms (default 60000)
  MOVO_WEB_INFRA_BRIDGE      informational only (used by the plugin, not here)
"""
from __future__ import annotations

import base64
import binascii
import http.client
import importlib.util
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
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
SELF_PORT = int(os.environ.get("MOVO_WEB_INFRA_PORT") or (sys.argv[1] if len(sys.argv) > 1 else "17896"))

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
    """GET a public URL. `accept` is "html" or "image". Raises FetchError."""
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
# HTTP server
# ---------------------------------------------------------------------------
def health_payload():
    return {
        "ok": True,
        "service": SERVICE,
        "port": SELF_PORT,
        "search": {"engine": ENGINE},
        "extract": {"engine": "webxtract"},
        "ocr": {"engine": "rapidocr", "available": bool(OCR_AVAILABLE),
                **({"error": OCR_ERROR} if OCR_ERROR else {})},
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

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            return self._send(health_payload())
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
        if parsed.path not in ("/extract", "/ocr"):
            return self._send({"ok": False, "error": "not found"}, 404)
        payload = self._read_json()
        if payload is None:
            return
        if parsed.path == "/extract":
            result = handle_extract(payload)
            print(f"[web-infra] extract url={payload.get('url')!r} ok={result['ok']} "
                  f"chars={result.get('contentChars', 0)} ms={result.get('ms', 0)}"
                  + (f" error={result.get('error')}" if not result.get("ok") else ""), flush=True)
        else:
            result = handle_ocr(payload)
            src = "base64" if payload.get("image_base64") else payload.get("image_url")
            print(f"[web-infra] ocr src={str(src)[:120]!r} ok={result['ok']} "
                  f"lines={len(result.get('lines', []))} ms={result.get('ms', 0)}"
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
    print(f"web-infra bridge on 0.0.0.0:{SELF_PORT} (node={NODE}, engine={ENGINE}, "
          f"extract=webxtract, ocr={'rapidocr' if available else 'unavailable: ' + str(error)})", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", SELF_PORT), WebInfraHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
