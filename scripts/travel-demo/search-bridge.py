"""Host-side search bridge for the MOVO travel demo (T-0096).

The DSH runtime host container has no direct internet access, so the
`movo-travel-tools` plugin calls this small HTTP server on the host through
`http://host.docker.internal:17890`.  The bridge shells out to the keyless
`@liustack/modsearch` CLI (engine: keenable) and returns a compact JSON shape:

    GET /health            -> {"ok": true, "service": "movo-search-bridge"}
    GET /search?q=&n=5     -> {"ok": true, "query": "...", "engine": "keenable",
                               "items": [{"title","url","snippet","source","publishedAt"}],
                               "error": null}

Search failures never crash the server: they come back as `{"ok": false,
"error": "..."}` (HTTP 200) so the plugin can return `ok:false` to the model.

Run (on the Windows host):
    python D:\\movo-poc\\movo\\scripts\\travel-demo\\search-bridge.py 17890

Environment overrides (optional):
    MOVO_MODSEARCH_NODE  node executable        (default: bundled DSH node)
    MOVO_MODSEARCH_JS    modsearch dist/main.js (default: desktop profile install)
    MOVO_SEARCH_TIMEOUT  modsearch timeout ms   (default: 60000)
"""
import json
import os
import subprocess
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_NODE = r"D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe"
DEFAULT_MODSEARCH = r"C:\Users\28680\.dsh\profiles\desktop\node_modules\@liustack\modsearch\dist\main.js"

NODE = os.environ.get("MOVO_MODSEARCH_NODE") or DEFAULT_NODE
MODSEARCH = os.environ.get("MOVO_MODSEARCH_JS") or DEFAULT_MODSEARCH
SEARCH_TIMEOUT_MS = int(os.environ.get("MOVO_SEARCH_TIMEOUT") or "60000")
SUBPROCESS_TIMEOUT_S = max(10, SEARCH_TIMEOUT_MS // 1000 + 30)
ENGINE = "keenable"
DEFAULT_RESULTS = 5
MAX_RESULTS = 8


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
    except subprocess.TimeoutExpired:
        error = f"modsearch timeout after {SUBPROCESS_TIMEOUT_S}s"
    except Exception as exc:  # noqa: BLE001 - a broken search must not kill the bridge
        error = str(exc)[:300]

    items = _compact_items(data, max_results) if isinstance(data, dict) else []
    ok = error is None and isinstance(data, dict)
    if ok and not items:
        # A valid response with zero hits is still a successful search.
        ok = True
    return {
        "ok": ok,
        "query": query,
        "engine": engine,
        "items": items,
        "error": None if ok else (error or "search failed"),
    }


class SearchBridgeHandler(BaseHTTPRequestHandler):
    server_version = "MovoSearchBridge/1.0"

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            return self._send({"ok": True, "service": "movo-search-bridge", "engine": ENGINE})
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
            print(f"[search-bridge] q={query!r} n={n} ok={result['ok']} items={len(result['items'])}"
                  + (f" error={result['error']}" if result.get("error") else ""), flush=True)
            return self._send(result)
        return self._send({"ok": False, "error": "not found"}, 404)

    def log_message(self, *args):  # keep stdout for one-line search logs only
        pass


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 17890
    server = ThreadingHTTPServer(("0.0.0.0", port), SearchBridgeHandler)
    print(f"search bridge on 0.0.0.0:{port} (node={NODE}, engine={ENGINE})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
