#!/usr/bin/env python3
"""Host bridge for the MOVO ``sandbox_exec`` tool (T-0105c / GitHub #20).

A small, dependency-free HTTP server (stdlib only) that runs short
Python/Node snippets for authorized business agents:

    GET  /health  -> service + executor + effective quotas
    POST /exec    -> {code, language, stdin?, timeout_seconds?, agent_key?, session_id?}

Isolation is delegated to Docker: every call gets a brand-new throwaway
container with ``--network none``, a read-only rootfs, 256 MiB RAM, 0.5 CPU,
64 pids, all capabilities dropped and no-new-privileges. Only a per-call temp
directory is bind-mounted at /work. If Docker or a language image is missing
the bridge can fall back to a *clearly marked, weak* local subprocess (see
``executor`` / ``isolation`` in /health and every /exec response); that mode
is not a security boundary. See README.md.

Run:  python bridge.py [port]
Port: MOVO_SANDBOX_EXEC_PORT (default 17897)
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SERVICE = "movo-sandbox-exec"
VERSION = "0.1.0"
DEFAULT_PORT = 17897

QUOTAS_PATH = Path(os.environ.get("MOVO_SANDBOX_EXEC_QUOTAS") or (HERE / "quotas.json"))
STATE_PATH = Path(os.environ.get("MOVO_SANDBOX_EXEC_STATE") or (HERE / "state" / "quota.json"))
RUNS_DIR = Path(os.environ.get("MOVO_SANDBOX_EXEC_RUNS") or (HERE / "state" / "runs"))
PORT = int(os.environ.get("MOVO_SANDBOX_EXEC_PORT") or DEFAULT_PORT)
BIND = os.environ.get("MOVO_SANDBOX_EXEC_HOST") or "0.0.0.0"
QUEUE_WAIT_S = max(0.0, float(os.environ.get("MOVO_SANDBOX_EXEC_QUEUE_WAIT_S") or 0.5))

DEFAULT_QUOTAS = {
    "per_hour": 20,
    "max_timeout_s": 30,
    "max_concurrent": 2,
    "max_output_bytes": 65536,
}
DEFAULT_TIMEOUT_S = 10.0
MIN_TIMEOUT_S = 0.1
MAX_CODE_CHARS = 100_000
MAX_STDIN_BYTES = 200_000
MAX_REQUEST_BYTES = 1_000_000
QUOTA_WINDOW_S = 3600

# Docker resource envelope (fixed; the adjustable business limits live in
# quotas.json). Kept as named constants so the README and selftest agree.
MEMORY = "256m"
CPUS = "0.5"
PIDS_LIMIT = "64"

LANGUAGES: dict[str, dict[str, Any]] = {
    "python": {
        "suffix": "code.py",
        "entrypoint": "python3",
        "image_env": "MOVO_SANDBOX_EXEC_PYTHON_IMAGE",
        "containers": ["movo-sandbox-manager-1", "movo-document-api-1", "movo-chat-api-1"],
        "images": [
            "registry.cn-beijing.aliyuncs.com/himovo-cn/movo-sandbox-manager:latest",
            "registry.cn-beijing.aliyuncs.com/himovo-cn/movo-document-parser:latest",
            "registry.cn-beijing.aliyuncs.com/himovo-cn/movo-chat-api:local",
        ],
        "probe": ["-c", "print('ok')"],
    },
    "node": {
        "suffix": "code.js",
        "entrypoint": "node",
        "image_env": "MOVO_SANDBOX_EXEC_NODE_IMAGE",
        "containers": ["movo-dsh-runtime-host-1"],
        "images": ["registry.cn-beijing.aliyuncs.com/himovo-cn/movo-dsh-runtime-host:local"],
        "probe": ["-e", "console.log('ok')"],
    },
}


# ---------------------------------------------------------------------------
# small utilities
# ---------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log(event: str, **fields: Any) -> None:
    row = {"ts": _now_iso(), "event": event, **fields}
    try:
        print(json.dumps(row, ensure_ascii=False), flush=True)
    except Exception:  # pragma: no cover - logging must never break a request
        pass


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except Exception as exc:  # corrupted config: report, don't crash
        _log("json_read_failed", path=str(path), error=str(exc)[:200])
        return None


def load_quotas() -> dict[str, int]:
    """Read quotas.json on every request so a test (or operator) can adjust it live."""
    raw = _read_json(QUOTAS_PATH)
    values: dict[str, int] = {}
    for key, default in DEFAULT_QUOTAS.items():
        value = raw.get(key) if isinstance(raw, dict) else None
        try:
            number = int(value) if value is not None and not isinstance(value, bool) else default
        except (TypeError, ValueError):
            number = default
        if key == "per_hour":
            number = max(0, number)
        elif key == "max_timeout_s":
            number = max(1, number)
        elif key == "max_concurrent":
            number = max(1, number)
        elif key == "max_output_bytes":
            number = max(256, number)
        values[key] = number
    return values


# ---------------------------------------------------------------------------
# quota store (per rolling hour, persisted so restarts keep the budget)
# ---------------------------------------------------------------------------
_STATE_LOCK = threading.Lock()


def _quota_key(body: dict[str, Any]) -> str:
    for name, prefix in (("agent_key", ""), ("session_id", "session:")):
        value = body.get(name)
        if isinstance(value, str) and value.strip():
            return (prefix + value.strip()[:128])[:160]
    return "default"


def _prune(times: list[float], now: float) -> list[float]:
    return [value for value in times if now - QUOTA_WINDOW_S < value <= now + 5]


def reserve_quota(key: str, per_hour: int) -> dict[str, Any]:
    """Reserve one execution in the rolling-hour window for ``key``.

    Returns ``{"allowed": True, "used": n}`` or
    ``{"allowed": False, "retry_after_s": s, "used": n}``.
    A per_hour of 0 blocks everything (useful to test/disable).
    """
    now = time.time()
    with _STATE_LOCK:
        state = _read_json(STATE_PATH)
        buckets = state.get("buckets") if isinstance(state, dict) else None
        if not isinstance(buckets, dict):
            buckets = {}
        times = _prune([float(value) for value in (buckets.get(key) or []) if isinstance(value, (int, float))], now)
        if len(times) >= per_hour:
            retry_after = 1
            if times:
                retry_after = max(1, int(math.ceil(times[0] + QUOTA_WINDOW_S - now)))
            return {"allowed": False, "retry_after_s": retry_after, "used": len(times)}
        times.append(now)
        buckets[key] = times
        # opportunistic cleanup of idle buckets so the state file stays small
        for other in list(buckets):
            if other == key:
                continue
            kept = _prune([float(value) for value in buckets[other] if isinstance(value, (int, float))], now)
            if kept:
                buckets[other] = kept
            else:
                buckets.pop(other, None)
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "buckets": buckets}, ensure_ascii=False), "utf-8")
        os.replace(tmp, STATE_PATH)
        return {"allowed": True, "used": len(times)}


# ---------------------------------------------------------------------------
# concurrency limiter
# ---------------------------------------------------------------------------
class ConcurrencyLimiter:
    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._active = 0
        self._limit = 1

    def acquire(self, limit: int, wait_s: float) -> bool:
        deadline = time.monotonic() + max(0.0, wait_s)
        with self._cv:
            self._limit = max(1, int(limit))
            while self._active >= self._limit:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cv.wait(remaining)
            self._active += 1
            return True

    def release(self) -> None:
        with self._cv:
            self._active = max(0, self._active - 1)
            self._cv.notify_all()


limiter = ConcurrencyLimiter()


# ---------------------------------------------------------------------------
# engine detection
# ---------------------------------------------------------------------------
def _run(args: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(args, capture_output=True, timeout=timeout)


def _docker_version() -> str:
    if not shutil.which("docker"):
        return ""
    try:
        result = _run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=10)
    except Exception:
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", "replace").strip()


def _container_image(name: str) -> str:
    try:
        result = _run(["docker", "inspect", "--format", "{{.Config.Image}}", name], timeout=10)
    except Exception:
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", "replace").strip()


def _image_exists(image: str) -> bool:
    try:
        result = _run(["docker", "image", "inspect", image], timeout=15)
    except Exception:
        return False
    return result.returncode == 0


def _probe_image(image: str, language: str) -> bool:
    """Actually start a short throwaway container to prove the entrypoint exists."""
    spec = LANGUAGES[language]
    args = ["docker", "run", "--rm", "--network", "none", "--entrypoint", spec["entrypoint"], image, *spec["probe"]]
    try:
        result = _run(args, timeout=30)
    except Exception:
        return False
    return result.returncode == 0


def resolve_image(language: str) -> str:
    spec = LANGUAGES[language]
    override = os.environ.get(spec["image_env"], "").strip()
    candidates: list[str] = [override] if override else []
    for container in spec["containers"]:
        image = _container_image(container)
        if image and image not in candidates:
            candidates.append(image)
    candidates.extend(spec["images"])
    for image in candidates:
        if _image_exists(image) and _probe_image(image, language):
            return image
    return ""


def _local_node() -> str:
    override = os.environ.get("MOVO_SANDBOX_EXEC_NODE", "").strip()
    if override and Path(override).exists():
        return override
    return shutil.which("node") or ""


def detect_executor() -> dict[str, Any]:
    """Pick docker (preferred) or the explicitly-degraded local subprocess fallback."""
    prefer = (os.environ.get("MOVO_SANDBOX_EXEC_EXECUTOR") or "auto").strip().lower()
    docker_version = _docker_version()
    images: dict[str, str] = {}
    if docker_version:
        for language in LANGUAGES:
            if prefer == "local":
                break
            images[language] = resolve_image(language)
    docker_ready = bool(docker_version) and all(images.get(language) for language in LANGUAGES)

    engine: dict[str, Any] = {
        "docker": {"available": bool(docker_version), "server_version": docker_version or ""},
        "python": {"image": images.get("python", ""), "entrypoint": "python3"},
        "node": {"image": images.get("node", ""), "entrypoint": "node"},
        "local": {"python": sys.executable, "node": _local_node()},
    }
    if prefer == "docker" or (prefer == "auto" and docker_ready):
        executor = "docker"
    elif prefer == "local" or docker_version:
        executor = "local"
    else:
        # No docker at all -> local fallback (documented as not isolated).
        executor = "local"
    return {
        "executor": executor,
        "docker_ready": docker_ready,
        "image_ready": bool(images.get("python")) and bool(images.get("node")),
        "engine": engine,
        "images": images,
    }


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------
def _decode_prefix(data: bytes) -> str:
    return data.decode("utf-8", "replace").rstrip("\x00")


def _docker_command(run_dir: Path, language: str, image: str) -> list[str]:
    spec = LANGUAGES[language]
    name = f"movo-sandbox-{uuid.uuid4().hex[:12]}"
    return [
        # ``-i`` keeps STDIN open inside the container; without it the runtime
        # gets an immediate EOF and the request's ``stdin`` is silently lost.
        "docker", "run", "-i", "--rm", "--name", name,
        "--network", "none",
        "--memory", MEMORY, "--cpus", CPUS, "--pids-limit", PIDS_LIMIT,
        "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "-v", f"{run_dir}:/work:rw", "-w", "/work",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONUNBUFFERED=1",
        "--entrypoint", spec["entrypoint"], image, f"/work/{spec['suffix']}",
    ]


def _run_process(cmd: list[str], *, cwd: Path, stdin_data: bytes | None,
                 timeout_s: float, max_output_bytes: int, container_name: str = "") -> dict[str, Any]:
    """Run one child with bounded output capture and a hard wall-clock timeout."""
    started = time.monotonic()
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=None if container_name else _local_env(cwd),
    )
    box: dict[str, Any] = {"stdout": b"", "stderr": b"", "out_trunc": False, "err_trunc": False}

    def pump(stream: Any, key: str, trunc_key: str) -> None:
        parts: list[bytes] = []
        total = 0
        truncated = False
        try:
            while True:
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    break
                remaining = max_output_bytes - total
                if remaining > 0:
                    keep = chunk[:remaining]
                    parts.append(keep)
                    total += len(keep)
                    if len(keep) < len(chunk):
                        truncated = True
                else:
                    truncated = True
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass
        box[key] = b"".join(parts)
        box[trunc_key] = truncated

    def feed() -> None:
        try:
            if stdin_data:
                proc.stdin.write(stdin_data)
            proc.stdin.close()
        except Exception:
            pass

    readers = [
        threading.Thread(target=pump, args=(proc.stdout, "stdout", "out_trunc"), daemon=True),
        threading.Thread(target=pump, args=(proc.stderr, "stderr", "err_trunc"), daemon=True),
        threading.Thread(target=feed, daemon=True),
    ]
    for thread in readers:
        thread.start()

    timed_out = False
    try:
        exit_code: int | None = proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        if container_name:
            try:
                subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, timeout=20)
            except Exception:
                pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        exit_code = None
    duration_ms = int((time.monotonic() - started) * 1000)
    for thread in readers:
        thread.join(timeout=5)
    for stream in (proc.stdout, proc.stderr):
        try:
            stream.close()
        except Exception:
            pass
    return {
        "exit_code": exit_code,
        "stdout_bytes": box["stdout"],
        "stderr_bytes": box["stderr"],
        "timed_out": timed_out,
        "truncated": bool(box["out_trunc"] or box["err_trunc"]),
        "duration_ms": duration_ms,
    }


def _local_env(cwd: Path) -> dict[str, str]:
    """A minimal environment for the (degraded) local fallback. No tokens/secrets."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "SYSTEMROOT": os.environ.get("SystemRoot", r"C:\Windows"),
        "TEMP": str(cwd),
        "TMP": str(cwd),
        "HOME": str(cwd),
        "USERPROFILE": str(cwd),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
    }
    return {key: value for key, value in env.items() if value}


def execute(code: str, language: str, stdin_data: bytes | None, timeout_s: float,
            max_output_bytes: int, executor_state: dict[str, Any]) -> dict[str, Any]:
    """Execute one snippet. Always returns a dict; never raises for user code."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=str(RUNS_DIR)))
    spec = LANGUAGES[language]
    code_path = run_dir / spec["suffix"]
    code_path.write_text(code, "utf-8", newline="\n")
    try:
        if executor_state["executor"] == "docker":
            image = executor_state["images"].get(language) or ""
            if not image:
                return {"ok": False, "error": "executor_unavailable",
                        "message": f"没有可用的 {language} Docker 镜像"}
            for attempt in (1, 2):
                cmd = _docker_command(run_dir, language, image)
                name = cmd[cmd.index("--name") + 1]
                result = _run_process(
                    cmd, cwd=run_dir, stdin_data=stdin_data, timeout_s=timeout_s,
                    max_output_bytes=max_output_bytes, container_name=name,
                )
                # Observed once on Windows: one of two simultaneous `docker run`
                # CLI wrappers exited after ~200ms with STATUS_CONTROL_C_EXIT
                # (0xC000013A) and no output. It is a wrapper failure, not a
                # container result. Retry exactly that signature once (same
                # run dir, a fresh container name) so a transient CLI abort does
                # not turn into a bogus exit_code for the caller. A real user
                # program that exits 0xC000013A almost always printed something.
                if (attempt == 1 and result["exit_code"] == 0xC000013A
                        and not result["stdout_bytes"] and not result["stderr_bytes"]):
                    _log("docker_cli_retry", reason="early_exit_0xC000013A_without_output",
                         name=name, duration_ms=result["duration_ms"])
                    continue
                break
            executor_used = "docker"
            isolation = "docker"
        elif executor_state["executor"] == "local":
            if language == "python":
                cmd = [sys.executable, "-I", str(code_path)]
            else:
                node = _local_node()
                if not node:
                    return {"ok": False, "error": "executor_unavailable",
                            "message": "本机 fallback 模式下找不到 node 可执行文件（MOVO_SANDBOX_EXEC_NODE）"}
                cmd = [node, str(code_path)]
            result = _run_process(
                cmd, cwd=run_dir, stdin_data=stdin_data, timeout_s=timeout_s,
                max_output_bytes=max_output_bytes,
            )
            executor_used = "local"
            isolation = "none"
        else:  # pragma: no cover - defensive
            return {"ok": False, "error": "executor_unavailable"}
    except FileNotFoundError as exc:
        return {"ok": False, "error": "executor_unavailable", "message": str(exc)[:400], "duration_ms": 0}
    except Exception as exc:  # e.g. docker CLI failed to start
        return {"ok": False, "error": "executor_error", "message": f"{type(exc).__name__}: {exc}"[:600], "duration_ms": 0}
    finally:
        try:
            shutil.rmtree(run_dir)
        except Exception:
            pass

    stdout = _decode_prefix(result["stdout_bytes"])
    stderr = _decode_prefix(result["stderr_bytes"])
    base: dict[str, Any] = {
        "language": language,
        "duration_ms": result["duration_ms"],
        "truncated": result["truncated"],
        "stdout": stdout,
        "stderr": stderr,
        "executor": executor_used,
        "isolation": isolation,
    }
    if result["timed_out"]:
        base.update({
            "ok": False,
            "error": "timeout",
            "message": f"执行超过 {timeout_s:g} 秒，已终止沙箱",
            "exit_code": None,
            "timeout_seconds": timeout_s,
        })
        return base
    base.update({
        "ok": True,
        "exit_code": result["exit_code"],
        "timeout_seconds": timeout_s,
    })
    return base


# ---------------------------------------------------------------------------
# request validation
# ---------------------------------------------------------------------------
def validate_request(body: Any, quotas: dict[str, int]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(body, dict):
        return None, "请求体必须是 JSON 对象"
    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        return None, "code 必须是非空字符串"
    if len(code) > MAX_CODE_CHARS:
        return None, f"code 过长（最多 {MAX_CODE_CHARS} 字符）"
    language = body.get("language")
    if not isinstance(language, str) or language.strip().lower() not in LANGUAGES:
        return None, "language 只能是 python 或 node"
    language = language.strip().lower()
    stdin = body.get("stdin")
    if stdin is None:
        stdin_data = b""
    elif isinstance(stdin, str):
        stdin_data = stdin.encode("utf-8")
    else:
        return None, "stdin 必须是字符串"
    if len(stdin_data) > MAX_STDIN_BYTES:
        return None, f"stdin 过长（最多 {MAX_STDIN_BYTES} 字节）"
    raw_timeout = body.get("timeout_seconds")
    timeout_s = min(DEFAULT_TIMEOUT_S, float(quotas["max_timeout_s"]))
    if raw_timeout is not None:
        if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)) or not math.isfinite(float(raw_timeout)):
            return None, "timeout_seconds 必须是数字"
        requested = float(raw_timeout)
        if requested <= 0:
            return None, "timeout_seconds 必须大于 0"
        timeout_s = min(max(requested, MIN_TIMEOUT_S), float(quotas["max_timeout_s"]))
    return {
        "code": code,
        "language": language,
        "stdin_data": stdin_data,
        "timeout_s": timeout_s,
        "quota_key": _quota_key(body),
    }, None


def _body_error(message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": "invalid_request", "message": message, **extra}


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------
class BridgeHTTPServer(ThreadingHTTPServer):
    """Report a dropped client connection as one log line instead of a traceback."""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:  # noqa: D401
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            _log("client_disconnected", remote=str(client_address[0]) if client_address else "",
                 error=f"{type(exc).__name__}: {exc}"[:200])
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server_version = "movo-sandbox-exec/0.1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # The default access log includes full paths; keep only a compact line.
        _log("http", remote=self.client_address[0], line=(fmt % args)[:240])

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send_json(200, health_payload())
            return
        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path != "/exec":
            self._send_json(404, {"ok": False, "error": "not_found"})
            return
        started = time.monotonic()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json(200, _body_error("缺少请求体"))
            return
        if length > MAX_REQUEST_BYTES:
            # Do not read an unbounded body.
            self.close_connection = True
            self._send_json(200, _body_error(f"请求体过大（最多 {MAX_REQUEST_BYTES} 字节）"))
            return
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(200, _body_error("请求体不是合法 JSON"))
            return

        quotas = load_quotas()
        parsed, error = validate_request(body, quotas)
        if error or parsed is None:
            self._send_json(200, _body_error(error or "invalid_request"))
            return

        if not limiter.acquire(quotas["max_concurrent"], QUEUE_WAIT_S):
            self._send_json(200, {
                "ok": False, "error": "concurrency_limit",
                "message": "并发执行已满，请稍后再试",
                "retry_after_s": 1,
                "max_concurrent": quotas["max_concurrent"],
            })
            return
        try:
            reservation = reserve_quota(parsed["quota_key"], quotas["per_hour"])
            if not reservation["allowed"]:
                self._send_json(200, {
                    "ok": False, "error": "quota_exceeded",
                    "message": "本小时沙箱执行配额已用尽",
                    "retry_after_s": reservation["retry_after_s"],
                    "quota_key": parsed["quota_key"],
                    "per_hour": quotas["per_hour"],
                    "used": reservation["used"],
                })
                return
            executor_state = STATE
            result = execute(
                parsed["code"], parsed["language"], parsed["stdin_data"], parsed["timeout_s"],
                quotas["max_output_bytes"], executor_state,
            )
        finally:
            limiter.release()

        result.setdefault("truncated", False)
        result["request_ms"] = int((time.monotonic() - started) * 1000)
        _log("exec", ok=result.get("ok"), error=result.get("error"), language=parsed["language"],
             exit_code=result.get("exit_code"), duration_ms=result.get("duration_ms"),
             truncated=result.get("truncated"), executor=executor_state["executor"],
             quota_key=parsed["quota_key"])
        self._send_json(200, result)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_json(405, {"ok": False, "error": "method_not_allowed"})


def health_payload() -> dict[str, Any]:
    quotas = load_quotas()
    return {
        "ok": True,
        "service": SERVICE,
        "version": VERSION,
        "pid": os.getpid(),
        "port": PORT,
        "bind": BIND,
        "executor": STATE["executor"],
        "isolation": "docker" if STATE["executor"] == "docker" else "none",
        "degraded": STATE["executor"] != "docker",
        "engine": {
            **STATE["engine"],
            "docker_ready": STATE["docker_ready"],
            "image_ready": STATE["image_ready"],
        },
        "quotas": quotas,
        "queue_wait_s": QUEUE_WAIT_S,
        "limits": {
            "memory": MEMORY, "cpus": CPUS, "pids_limit": int(PIDS_LIMIT),
            "max_code_chars": MAX_CODE_CHARS, "max_stdin_bytes": MAX_STDIN_BYTES,
            "max_request_bytes": MAX_REQUEST_BYTES,
        },
        "started_at": STARTED_AT,
        "uptime_seconds": int(time.time() - STARTED_EPOCH),
    }


STATE: dict[str, Any] = {}
STARTED_AT = _now_iso()
STARTED_EPOCH = time.time()


def main() -> int:
    global STATE, STARTED_AT, STARTED_EPOCH
    STARTED_AT = _now_iso()
    STARTED_EPOCH = time.time()
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    STATE = detect_executor()
    _log("startup", service=SERVICE, port=PORT, bind=BIND, executor=STATE["executor"],
         docker_ready=STATE["docker_ready"], images=STATE["images"], quotas=load_quotas())
    if STATE["executor"] != "docker":
        _log("degraded", message="Docker 隔离不可用，正在使用非隔离的本机 fallback；详见 README")
    server = BridgeHTTPServer((BIND, PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
