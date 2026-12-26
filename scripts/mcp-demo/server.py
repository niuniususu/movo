#!/usr/bin/env python3
"""MOVO MCP demo server — a tiny MCP *Streamable HTTP* server using only the stdlib.

It exists to prove the MOVO gateway's MCP direct-connect lane end to end:
  * one endpoint: POST /mcp  (JSON-RPC 2.0, JSON responses, no GET SSE stream)
  * protocol: MCP Streamable HTTP, protocol version 2025-06-18
  * tools: add_numbers {a,b} -> structuredContent {result,a,b,operator}
           now_time {}       -> structuredContent {time,timezone,epochMs}
  * read-only observability: GET /health, GET /__demo/stats, POST /__demo/reset

Why plain HTTP responses (not text/event-stream)? MOVO's
services/chat-api/app/services/mcp_streamable_http.py accepts both; returning
application/json keeps the demo dependency-free and deterministic.

Auth is off by default. Set MOVO_MCP_DEMO_KEY=<secret> to require the header
`X-Demo-Key: <secret>` on /mcp (MCP clients configured by MOVO with
authType=api_key + apiKeyHeader=X-Demo-Key + authToken, or with a static
config.headers entry, will then work).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = {"2025-06-18", "2025-03-26", "2024-11-05"}
SERVER_NAME = "movo-mcp-demo"
SERVER_VERSION = "1.0.0"
SHANGHAI = timezone(timedelta(hours=8))

MAX_BODY_BYTES = 2_000_000
MAX_RECORDED_REQUESTS = 300
MAX_RECORDED_CALLS = 100

_ADD_NUMBERS = {
    "name": "add_numbers",
    "title": "两数相加",
    "description": "计算两个数字的和 a + b 并返回精确结果。适用于任何需要加法运算的问题（演示用 MCP 工具）。",
    "inputSchema": {
        "type": "object",
        "properties": {
            "a": {"type": "number", "description": "第一个加数（必填）"},
            "b": {"type": "number", "description": "第二个加数（必填）"},
        },
        "required": ["a", "b"],
        "additionalProperties": False,
    },
    "outputSchema": {
        "type": "object",
        "properties": {
            "result": {"type": "number", "description": "a 与 b 的和"},
            "a": {"type": "number"},
            "b": {"type": "number"},
            "operator": {"type": "string", "const": "add"},
        },
        "required": ["result", "a", "b", "operator"],
        "additionalProperties": False,
    },
    "annotations": {
        "title": "两数相加",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
}

_NOW_TIME = {
    "name": "now_time",
    "title": "当前时间",
    "description": "返回服务器当前时间：Asia/Shanghai 时区的 ISO 8601 时间字符串、时区名与 epoch 毫秒时间戳。",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "outputSchema": {
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "ISO 8601 带 +08:00 偏移"},
            "timezone": {"type": "string", "const": "Asia/Shanghai"},
            "epochMs": {"type": "integer", "description": "Unix epoch 毫秒"},
        },
        "required": ["time", "timezone", "epochMs"],
        "additionalProperties": False,
    },
    "annotations": {
        "title": "当前时间",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
}

TOOLS = [_ADD_NUMBERS, _NOW_TIME]
TOOL_NAMES = {tool["name"] for tool in TOOLS}

_lock = threading.Lock()
_stats: dict[str, Any] = {
    "startedAt": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
    "seq": 0,
    "byMethod": {},
    "requests": [],
    "toolCalls": [],
    "mainIds": [],
    "userIds": [],
}


class ToolInputError(ValueError):
    """The tool was called with arguments that do not match its inputSchema."""


def _now_iso() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="milliseconds")


def _number(name: str, value: Any) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolInputError(f"argument {name!r} must be a number")
    return value


def _call_tool(name: str, arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ToolInputError("arguments must be an object")
    if name == "add_numbers":
        a = _number("a", arguments.get("a"))
        b = _number("b", arguments.get("b"))
        total: float | int = a + b
        if isinstance(total, float):
            total = round(total, 12)
        structured = {"result": total, "a": a, "b": b, "operator": "add"}
        return {
            "content": [{"type": "text", "text": f"{a} + {b} = {total}"}],
            "structuredContent": structured,
            "isError": False,
        }
    if name == "now_time":
        if arguments:
            raise ToolInputError("now_time takes no arguments")
        now = datetime.now(SHANGHAI)
        structured = {
            "time": now.isoformat(timespec="seconds"),
            "timezone": "Asia/Shanghai",
            "epochMs": int(time.time() * 1000),
        }
        return {
            "content": [{"type": "text", "text": f"当前时间：{structured['time']}（{structured['timezone']}）"}],
            "structuredContent": structured,
            "isError": False,
        }
    raise KeyError(name)


def _selected_headers(headers: Any) -> dict[str, str]:
    """Keep only headers that are useful as evidence; never store credentials."""
    wanted = (
        "accept",
        "content-type",
        "user-agent",
        "mcp-protocol-version",
        "mcp-session-id",
        "x-movo-main-id",
        "x-movo-user-id",
    )
    out = {}
    for key in wanted:
        value = headers.get(key)
        if value:
            out[key] = str(value)[:200]
    if headers.get("authorization"):
        out["authorization"] = "present"
    if headers.get("x-demo-key"):
        out["x-demo-key"] = "present"
    return out


def _remember_request(entry: dict[str, Any]) -> None:
    with _lock:
        _stats["seq"] += 1
        entry["seq"] = _stats["seq"]
        method = str(entry.get("rpcMethod") or "")
        _stats["byMethod"][method] = int(_stats["byMethod"].get(method, 0)) + 1
        _stats["requests"].append(entry)
        if len(_stats["requests"]) > MAX_RECORDED_REQUESTS:
            _stats["requests"] = _stats["requests"][-MAX_RECORDED_REQUESTS:]
        for header, bucket in (("x-movo-main-id", "mainIds"), ("x-movo-user-id", "userIds")):
            value = str((entry.get("headers") or {}).get(header) or "").strip()
            if value and value not in _stats[bucket]:
                _stats[bucket].append(value)


def _remember_tool_call(entry: dict[str, Any]) -> None:
    with _lock:
        _stats["toolCalls"].append(entry)
        if len(_stats["toolCalls"]) > MAX_RECORDED_CALLS:
            _stats["toolCalls"] = _stats["toolCalls"][-MAX_RECORDED_CALLS:]


def _snapshot_stats() -> dict[str, Any]:
    with _lock:
        return json.loads(json.dumps(_stats, ensure_ascii=False))


def _reset_stats() -> None:
    with _lock:
        _stats["seq"] = 0
        _stats["byMethod"] = {}
        _stats["requests"] = []
        _stats["toolCalls"] = []
        _stats["mainIds"] = []
        _stats["userIds"] = []
        _stats["resetAt"] = _now_iso()


def _rpc_error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def _rpc_result(message_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _handle_rpc(message: dict[str, Any], *, session_id: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Handle one JSON-RPC message. Returns (response|None, evidence)."""
    method = str(message.get("method") or "")
    message_id = message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    evidence: dict[str, Any] = {"rpcMethod": method, "rpcId": "" if message_id is None else str(message_id)}
    if method.startswith("notifications/") or message_id is None:
        # Notification (initialized / cancelled / ...): no JSON-RPC response.
        return None, evidence

    if method == "initialize":
        requested = str(params.get("protocolVersion") or "")
        negotiated = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        evidence["protocolVersion"] = negotiated
        evidence["clientInfo"] = params.get("clientInfo") or {}
        result = {
            "protocolVersion": negotiated,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": "演示服务器：add_numbers 计算两数之和，now_time 返回北京时间。",
        }
        evidence["ok"] = True
        return _rpc_result(message_id, result), evidence
    if method == "ping":
        evidence["ok"] = True
        return _rpc_result(message_id, {}), evidence
    if method == "tools/list":
        page = {"tools": TOOLS}
        evidence["ok"] = True
        evidence["toolCount"] = len(TOOLS)
        return _rpc_result(message_id, page), evidence
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        evidence["tool"] = tool_name
        evidence["arguments"] = arguments
        if tool_name not in TOOL_NAMES:
            evidence["ok"] = False
            evidence["error"] = "unknown tool"
            return _rpc_error(message_id, -32602, f"Unknown tool: {tool_name}"), evidence
        try:
            result = _call_tool(tool_name, arguments)
        except ToolInputError as exc:
            evidence["ok"] = False
            evidence["error"] = str(exc)
            _remember_tool_call({"at": _now_iso(), "tool": tool_name, "arguments": arguments, "ok": False, "error": str(exc)})
            return _rpc_error(message_id, -32602, f"Invalid params: {exc}"), evidence
        evidence["ok"] = True
        evidence["isError"] = bool(result.get("isError"))
        evidence["structuredContent"] = result.get("structuredContent")
        _remember_tool_call({
            "at": _now_iso(),
            "tool": tool_name,
            "arguments": arguments,
            "ok": not bool(result.get("isError")),
            "structuredContent": result.get("structuredContent"),
        })
        return _rpc_result(message_id, result), evidence
    evidence["ok"] = False
    evidence["error"] = "method not found"
    return _rpc_error(message_id, -32601, f"Method not found: {method}"), evidence


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MovoMcpDemo/1.0"
    sys_version = ""

    # -- plumbing ---------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003 - stdlib hook
        try:
            sys.stderr.write(f"[{_now_iso()}] {fmt % args}\n")
            sys.stderr.flush()
        except Exception:  # noqa: BLE001 - logging must never kill a request
            pass

    def _send(self, status: int, body: bytes | None, *, content_type: str = "application/json; charset=utf-8", extra: dict[str, str] | None = None) -> None:
        payload = body if body is not None else b""
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if payload and self.command != "HEAD":
            self.wfile.write(payload)

    def _json(self, status: int, value: Any, *, extra: dict[str, str] | None = None) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), extra=extra)

    def _path(self) -> str:
        path = urlparse(self.path).path
        return path.rstrip("/") or "/"

    def _auth_ok(self, path: str) -> bool:
        key = os.environ.get("MOVO_MCP_DEMO_KEY", "")
        if not key or path != "/mcp":
            return True
        return self.headers.get("X-Demo-Key", "") == key

    # -- verbs -------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib hook
        path = self._path()
        if path == "/health":
            self._json(200, {
                "status": "ok",
                "server": SERVER_NAME,
                "version": SERVER_VERSION,
                "transport": "streamable-http",
                "endpoint": "/mcp",
                "tools": sorted(TOOL_NAMES),
                "time": _now_iso(),
            })
            return
        if path == "/__demo/stats":
            snapshot = _snapshot_stats()
            snapshot["now"] = _now_iso()
            self._json(200, snapshot)
            return
        if path == "/":
            self._json(200, {
                "server": SERVER_NAME,
                "mcpEndpoint": "/mcp",
                "method": "POST JSON-RPC 2.0 (Streamable HTTP, JSON responses); GET /mcp is not an SSE stream",
                "endpoints": ["/health", "/__demo/stats", "POST /__demo/reset"],
                "tools": sorted(TOOL_NAMES),
            })
            return
        if path == "/mcp":
            self._json(405, {"error": "Method Not Allowed", "detail": "POST a JSON-RPC body to /mcp; this demo does not expose a GET SSE stream"}, extra={"Allow": "POST, DELETE"})
            return
        self._json(404, {"error": "not_found", "path": path})

    def do_POST(self) -> None:  # noqa: N802 - stdlib hook
        path = self._path()
        if path == "/__demo/reset":
            self._drain_body()
            _reset_stats()
            self._json(200, {"ok": True})
            return
        if path != "/mcp":
            self._drain_body()
            self._json(404, {"error": "not_found", "path": path})
            return
        if not self._auth_ok(path):
            self._drain_body()
            self._json(401, {"error": "unauthorized", "detail": "missing or wrong X-Demo-Key header"})
            return

        peer = self.client_address[0] if self.client_address else ""
        remote = f"{(self.headers.get('X-Forwarded-For') or peer).split(',')[0].strip()}"
        selected_headers = _selected_headers(self.headers)
        raw = self._read_body()
        if raw is None:
            self._json(413, _rpc_error(None, -32600, "Request body too large"))
            return
        incoming_session = str(self.headers.get("Mcp-Session-Id") or "").strip()
        session_id = incoming_session or uuid.uuid4().hex
        extra = {"Mcp-Session-Id": session_id}

        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            _remember_request({
                "at": _now_iso(), "remote": remote, "headers": selected_headers,
                "rpcMethod": "(parse-error)", "ok": False, "error": str(exc),
            })
            self._json(400, _rpc_error(None, -32700, "Parse error"), extra=extra)
            return
        if payload is None:
            self._json(400, _rpc_error(None, -32600, "Invalid Request: empty body"), extra=extra)
            return

        messages = payload if isinstance(payload, list) else [payload]
        if not messages or any(not isinstance(item, dict) for item in messages):
            _remember_request({
                "at": _now_iso(), "remote": remote, "headers": selected_headers,
                "rpcMethod": "(invalid-request)", "ok": False,
            })
            self._json(400, _rpc_error(None, -32600, "Invalid Request"), extra=extra)
            return

        responses: list[dict[str, Any]] = []
        for message in messages:
            response, evidence = _handle_rpc(message, session_id=session_id)
            evidence.update({"at": _now_iso(), "remote": remote, "headers": selected_headers})
            _remember_request(evidence)
            if response is not None:
                responses.append(response)

        if not responses:
            # All notifications: 202 Accepted with an empty body.
            self._send(202, None, extra=extra)
            return
        output: Any = responses if isinstance(payload, list) else responses[0]
        self._json(200, output, extra=extra)

    def do_DELETE(self) -> None:  # noqa: N802 - stdlib hook
        path = self._path()
        self._drain_body()
        if path == "/mcp":
            # Session termination: stateless demo, always acknowledged.
            self._send(204, None)
            return
        self._json(404, {"error": "not_found", "path": path})

    def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib hook
        self._drain_body()
        self._send(204, None, extra={"Allow": "GET, POST, DELETE, OPTIONS"})

    # -- body helpers --------------------------------------------------------
    def _content_length(self) -> int | None:
        try:
            return max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            return None

    def _drain_body(self) -> None:
        length = self._content_length()
        if length:
            try:
                self.rfile.read(length)
            except Exception:  # noqa: BLE001
                pass

    def _read_body(self) -> bytes | None:
        length = self._content_length()
        if length is None:
            self._drain_body()
            return b""
        if length > MAX_BODY_BYTES:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
            return None
        return self.rfile.read(length) if length else b""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MOVO MCP demo server (Streamable HTTP, stdlib only)")
    parser.add_argument("--host", default=os.environ.get("MOVO_MCP_DEMO_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MOVO_MCP_DEMO_PORT", "17899")))
    args = parser.parse_args(argv)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(f"[{_now_iso()}] {SERVER_NAME} {SERVER_VERSION} listening on http://{args.host}:{args.port}/mcp "
          f"(tools: {', '.join(sorted(TOOL_NAMES))}; auth={'on' if os.environ.get('MOVO_MCP_DEMO_KEY') else 'off'})",
          flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
