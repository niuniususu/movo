"""Offline contract selftest for the v3 -> v1 event normalization.

Run inside the chat-api container:

    docker exec movo-chat-api-1 python -m app.api.endpoints.events_v1_selftest

It feeds representative v3 projection events (see
``app/dsh_runtime/events/projection.py``) through ``V1EventNormalizer`` and
checks the documented v1 contract without calling a model.
"""
from __future__ import annotations

import sys
from typing import Any

from fastapi import HTTPException

from app.api.endpoints.events_v1 import V1EventNormalizer, error_from_http_exception

_checks = 0


def check(condition: bool, message: str) -> None:
    global _checks
    _checks += 1
    if not condition:
        raise AssertionError(message)


def v3(event_type: str, payload: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "v": 3,
        "event_id": "dsh-v3:x",
        "id": "dsh-v3:x",
        "ts": 1766000000000,
        "type": event_type,
        "revision": 1,
        "stream_seq": 1,
        "payload": payload or {},
    }
    event.update(extra)
    return event


def run(events: list[dict[str, Any]]) -> tuple[V1EventNormalizer, list[dict[str, Any]]]:
    normalizer = V1EventNormalizer()
    out: list[dict[str, Any]] = []
    for event in events:
        out.extend(normalizer.push(event))
    return normalizer, out


def assert_envelope(events: list[dict[str, Any]]) -> None:
    check([e["seq"] for e in events] == list(range(1, len(events) + 1)), "seq must be 1..N")
    for event in events:
        check(event["v"] == 1, "v must be 1")
        check(isinstance(event["ts"], int) and event["ts"] > 0, "ts must be epoch ms")
        check(isinstance(event["type"], str) and event["type"], "type must be present")


def test_happy_path() -> None:
    normalizer, events = run([
        v3("run.started", {"kernel": "dsh"}),
        v3("item.delta", {"text": "合同", "provisional": True}, item_kind="final_answer", item_id="m:a:1:1"),
        v3("item.delta", {"text": "审查", "provisional": True}, item_kind="final_answer", item_id="m:a:1:1"),
        v3("item.completed", {"text": "合同审查", "provisional": False}, item_kind="final_answer", item_id="m:a:1:1"),
        v3(
            "item.started",
            {"callId": "c1", "name": "knowledge_search", "display_name": "知识检索", "args": {"query": "违约金"}, "status": "running"},
            item_kind="tool",
            item_id="c1",
        ),
        v3(
            "item.completed",
            {
                "callId": "c1",
                "name": "knowledge_search",
                "display_name": "知识检索",
                "args": {"query": "违约金"},
                "status": "succeeded",
                "ok": True,
                "result_summary": "找到 2 条",
                "artifacts": [{"object_path": "a/b.md", "filename": "b.md", "title": "b"}],
            },
            item_kind="tool",
            item_id="c1",
        ),
        # Same artifact again as a standalone artifact item: deduplicated.
        v3("item.completed", {"object_path": "a/b.md", "filename": "b.md", "type": "md"}, item_kind="artifact", item_id="m:artifact:1"),
        v3("item.completed", {"object_path": "a/c.png", "filename": "c.png", "url": "http://x/c.png", "type": "png"}, item_kind="artifact", item_id="m:artifact:2"),
        v3("item.delta", {"text": "根据", "provisional": True}, item_kind="final_answer", item_id="m:a:2:1"),
        v3("item.delta", {"text": "检索", "provisional": True}, item_kind="final_answer", item_id="m:a:2:1"),
        v3("item.completed", {"text": "根据检索", "provisional": False}, item_kind="final_answer", item_id="m:a:2:1"),
        v3("run.completed", {"reason": "completed"}),
        v3("item.delta", {"text": "late"}, item_kind="final_answer"),
    ])
    assert_envelope(events)
    check(
        [e["type"] for e in events] == [
            "message.delta", "message.delta", "message.done",
            "tool.call", "tool.call", "artifact.created", "artifact.created",
            "message.delta", "message.delta", "message.done",
            "run.completed",
        ],
        f"unexpected happy-path types: {[e['type'] for e in events]}",
    )
    started, completed = events[3], events[4]
    check(started["status"] == "started" and started["input"] == {"query": "违约金"}, "tool started shape")
    check(started["displayName"] == "知识检索" and started["name"] == "knowledge_search", "tool names")
    check(completed["status"] == "completed" and completed["ok"] is True and completed["output"] == "找到 2 条", "tool completed shape")
    check(events[5]["artifact"]["object_path"] == "a/b.md", "artifact from tool result")
    check(events[6]["artifact"]["object_path"] == "a/c.png", "standalone artifact")
    check(events[9]["text"] == "根据检索" and events[10]["reason"] == "completed", "final text and reason")
    check(normalizer.terminal_emitted, "terminal flag")
    check(events[0]["ts"] == 1766000000000, "ts carried from v3 event")


def test_commentary_retraction() -> None:
    _, events = run([
        v3("item.delta", {"text": "我先查一下"}, item_kind="final_answer", item_id="m:a:1:1"),
        v3("item.completed", {"text": "我先查一下", "retract_provisional": True}, item_kind="commentary", item_id="m:a:1:1"),
        v3("item.started", {"callId": "c2", "name": "knowledge_search", "display_name": "知识检索", "args": {}}, item_kind="tool", item_id="c2"),
        v3("item.completed", {"callId": "c2", "name": "knowledge_search", "ok": True, "args": {}}, item_kind="tool", item_id="c2"),
        v3("item.delta", {"text": "结论"}, item_kind="final_answer", item_id="m:a:2:1"),
        v3("item.completed", {"text": "结论"}, item_kind="final_answer", item_id="m:a:2:1"),
        v3("run.completed", {"reason": "completed"}),
    ])
    assert_envelope(events)
    check([e["text"] for e in events if e["type"] == "message.done"] == ["我先查一下", "结论"], "commentary closes the first message")
    check(events[-1]["type"] == "run.completed", "terminal last")


def test_tool_failure_and_non_terminal_error() -> None:
    _, events = run([
        v3("item.failed", {"code": "model.request.failed", "message": "provider hiccup", "retryable": True}, item_kind="error", item_id="m"),
        v3("item.started", {"callId": "c3", "name": "run_script", "display_name": "脚本", "args": {"code": "x"}}, item_kind="tool", item_id="c3"),
        v3("item.failed", {"callId": "c3", "name": "run_script", "display_name": "脚本", "args": {"code": "x"}, "ok": False, "status": "failed", "error": "boom"}, item_kind="tool", item_id="c3"),
        v3("run.completed", {"reason": "completed"}),
    ])
    assert_envelope(events)
    check([e["type"] for e in events] == ["tool.call", "tool.call", "run.completed"], "non-terminal error item is dropped")
    failed = events[1]
    check(failed["status"] == "completed" and failed["ok"] is False, "failed tool still completes its lifecycle")
    check(failed["output"] == "boom" and failed["error"] == {"code": "tool_failed", "message": "boom"}, "tool failure shape")


def test_run_failed() -> None:
    normalizer, events = run([
        v3("run.failed", {"reason": "error", "code": "INSUFFICIENT_QUOTA", "message": "Provider quota exhausted", "retryable": False}),
        v3("run.completed", {"reason": "completed"}),
    ])
    assert_envelope(events)
    check(len(events) == 1, "only one terminal event")
    check(events[0] == {
        "v": 1, "seq": 1, "ts": 1766000000000, "type": "run.failed", "reason": "error",
        "error": {"code": "INSUFFICIENT_QUOTA", "message": "Provider quota exhausted", "retryable": False},
    }, f"run.failed shape: {events[0]}")
    check(normalizer.terminal_emitted, "terminal flag")


def test_access_revoked() -> None:
    _, events = run([{"type": "session.access.revoked", "session_id": "s1", "reason": "participant_removed"}])
    assert_envelope(events)
    check(events[0]["type"] == "run.failed" and events[0]["reason"] == "participant_removed", "revoked reason")
    check(events[0]["error"]["code"] == "session_access_revoked", "revoked error code")
    check(isinstance(events[0]["ts"], int) and events[0]["ts"] > 0, "revoked ts is minted")


def test_approval_and_question() -> None:
    _, events = run([
        v3("tool.approval.requested", {"callId": "c9", "name": "shell", "type": "must-not-override"}),
        v3("question.asked", {"questionId": "q1", "question": "继续吗？", "v": 3}),
        v3("item.started", {"questionId": "q2"}, item_kind="question"),
    ])
    assert_envelope(events)
    check([e["type"] for e in events] == ["approval.required", "question.asked", "question.asked"], "approval/question types")
    check(events[0]["type"] == "approval.required" and events[0]["callId"] == "c9" and events[0]["name"] == "shell", "approval passthrough")
    check("type" in events[0] and events[0]["type"] == "approval.required", "payload cannot override type")
    check(events[1]["v"] == 1 and events[1]["questionId"] == "q1", "reserved keys are not overwritten")


def test_ignored_and_missing_ts() -> None:
    _, events = run([
        v3("item.started", {"category": "compaction", "label": "context.compacting"}, item_kind="activity", item_id="a1"),
        v3("item.completed", {"category": "skill", "skill_name": "x"}, item_kind="activity", item_id="a2"),
        v3("kernel.native.event", {"foo": "bar"}),
        {"type": "run.completed", "payload": {"reason": "stop"}},
    ])
    assert_envelope(events)
    check([e["type"] for e in events] == ["run.completed"], "unknown/activity events are ignored")
    check(events[0]["ts"] > 1700000000000, "missing ts falls back to now")


def test_http_error_mapping() -> None:
    not_found = error_from_http_exception(HTTPException(
        status_code=404,
        detail={"code": "business_agent_not_found", "message": "不存在"},
    ))
    check(not_found == {"code": "business_agent_not_found", "message": "不存在", "status": 404}, "dict detail")
    conflict = error_from_http_exception(HTTPException(status_code=409, detail="already running"))
    check(conflict == {"code": "conflict", "message": "already running", "status": 409}, "string detail")
    unavailable = error_from_http_exception(HTTPException(
        status_code=503,
        detail={"code": "dsh_runtime_unavailable", "message": "down", "retryable": True},
    ))
    check(unavailable.get("retryable") is True and unavailable["status"] == 503, "extra detail preserved")
    event = V1EventNormalizer().fail(conflict)
    check(event["type"] == "run.failed" and event["reason"] == "conflict" and event["seq"] == 1, "fail event shape")


def main() -> int:
    for name, test in sorted(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
    print(f"events_v1 selftest OK: {_checks} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
