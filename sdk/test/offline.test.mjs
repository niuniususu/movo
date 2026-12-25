#!/usr/bin/env node
// Offline tests for the MOVO SDK: NDJSON parsing, event ordering, final-text
// accumulation, error mapping and the public agent call. No network is used;
// the real-service check lives in test/selftest.mjs.
import assert from "node:assert/strict";
import { createMovoClient, MovoApiError, MovoConfigError, MovoProtocolError } from "../dist/index.js";

const encoder = new TextEncoder();

function streamResponse(text, { status = 200, headers = {}, chunkSize = 11 } = {}) {
  const bytes = encoder.encode(text);
  const body = new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += chunkSize) controller.enqueue(bytes.slice(i, i + chunkSize));
      controller.close();
    },
  });
  return new Response(body, { status, headers });
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function ndjson(events, { heartbeats = false } = {}) {
  return events.map((event) => JSON.stringify(event)).join("\n") + "\n" + (heartbeats ? "\n\n" : "");
}

function fakeFetch(handler) {
  const calls = [];
  const fn = async (url, init) => {
    calls.push({ url: String(url), init });
    return handler(String(url), init);
  };
  fn.calls = calls;
  return fn;
}

const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}

const ev = (seq, type, fields = {}) => ({ v: 1, seq, ts: 1766000000000 + seq, type, ...fields });

test("chat(): streams NDJSON across chunk boundaries, keeps order and final text", async () => {
  const events = [
    ev(1, "message.delta", { text: "我先查一下" }),
    ev(2, "message.done", { text: "我先查一下" }),
    ev(3, "tool.call", { callId: "c1", name: "knowledge_search", displayName: "知识检索", status: "started", input: { query: "合同" } }),
    ev(4, "tool.call", { callId: "c1", name: "knowledge_search", displayName: "知识检索", status: "completed", input: { query: "合同" }, output: "找到 1 条", ok: true }),
    ev(5, "artifact.created", { artifact: { object_path: "a/b.md", filename: "b.md", type: "md" } }),
    ev(6, "message.delta", { text: "最终" }),
    ev(7, "message.delta", { text: "答案" }),
    ev(8, "message.done", { text: "最终答案" }),
    ev(9, "run.completed", { reason: "completed" }),
  ];
  const fetch = fakeFetch(() => streamResponse(ndjson(events, { heartbeats: true }), {
    headers: {
      "Content-Type": "application/x-ndjson",
      "X-Conversation-Id": "conv-1",
      "X-Message-Id": "msg-1",
      "X-User-Message-Id": "user-1",
    },
    chunkSize: 5,
  }));
  const client = createMovoClient({
    baseUrl: "http://movo.test/",
    token: "tok-123",
    agentKey: "contract-review",
    toolAuth: { crm: { headers: { "X-Api-Key": "k" } } },
    fetch,
  });
  const seen = [];
  const result = await client.chat({
    messages: [{ role: "user", content: "审查合同" }],
    conversationId: "conv-1",
    knowledgeQaEnabled: true,
    onEvent: async (event) => {
      await Promise.resolve();
      seen.push(`${event.seq}:${event.type}`);
    },
  });

  assert.equal(fetch.calls.length, 1);
  const call = fetch.calls[0];
  assert.equal(call.url, "http://movo.test/askai-api/api/v1/chat/stream");
  assert.equal(call.init.method, "POST");
  assert.equal(call.init.headers.Authorization, "Bearer tok-123");
  assert.equal(call.init.headers.Accept, "application/x-ndjson");
  const body = JSON.parse(call.init.body);
  assert.deepEqual(body, {
    messages: [{ role: "user", content: "审查合同" }],
    agentKey: "contract-review",
    conversationId: "conv-1",
    toolAuth: { crm: { headers: { "X-Api-Key": "k" } } },
    knowledgeQaEnabled: true,
  });

  assert.deepEqual(seen, [
    "1:message.delta", "2:message.done", "3:tool.call", "4:tool.call", "5:artifact.created",
    "6:message.delta", "7:message.delta", "8:message.done", "9:run.completed",
  ]);
  assert.deepEqual(result.events, events);
  assert.equal(result.text, "最终答案");
  assert.equal(result.status, "completed");
  assert.equal(result.terminal.type, "run.completed");
  assert.equal(result.terminal.reason, "completed");
  assert.equal(result.conversationId, "conv-1");
  assert.equal(result.messageId, "msg-1");
  assert.equal(result.userMessageId, "user-1");
});

test("chat(): per-call agentKey/toolAuth override client defaults", async () => {
  const events = [ev(1, "message.delta", { text: "hi" }), ev(2, "message.done", { text: "hi" }), ev(3, "run.completed", { reason: "completed" })];
  const fetch = fakeFetch(() => streamResponse(ndjson(events)));
  const client = createMovoClient({
    baseUrl: "http://movo.test/askai-api",
    token: "tok",
    agentKey: "contract-review",
    toolAuth: { a: { token: "1" } },
    fetch,
  });
  const result = await client.chat({
    messages: [{ role: "user", content: "hi" }],
    agentKey: "procurement",
    toolAuth: { b: { token: "2" } },
  });
  const body = JSON.parse(fetch.calls[0].init.body);
  assert.equal(body.agentKey, "procurement");
  assert.deepEqual(body.toolAuth, { b: { token: "2" } });
  assert.equal(result.text, "hi");
  assert.equal(result.status, "completed");
  assert.equal(result.conversationId, undefined);
});

test("chat(): tool failure and run.failed become a failed result, not a throw", async () => {
  const events = [
    ev(1, "tool.call", { callId: "c9", name: "run_script", displayName: "脚本", status: "completed", ok: false, output: "boom", error: { code: "tool_failed", message: "boom" } }),
    ev(2, "run.failed", { reason: "error", error: { code: "INSUFFICIENT_QUOTA", message: "Provider quota exhausted", retryable: false } }),
  ];
  const fetch = fakeFetch(() => streamResponse(ndjson(events)));
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", fetch });
  const result = await client.chat({ messages: [{ role: "user", content: "hi" }] });
  assert.equal(result.status, "failed");
  assert.equal(result.text, "");
  assert.equal(result.terminal.type, "run.failed");
  assert.equal(result.terminal.error.code, "INSUFFICIENT_QUOTA");
  assert.equal(result.events[0].ok, false);
});

test("chat(): a stream without a terminal event is reported as incomplete", async () => {
  const events = [ev(1, "message.delta", { text: "partial" })];
  const fetch = fakeFetch(() => streamResponse(ndjson(events)));
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", fetch });
  const result = await client.chat({ messages: [{ role: "user", content: "hi" }] });
  assert.equal(result.status, "incomplete");
  assert.equal(result.terminal, undefined);
  assert.equal(result.text, "partial");
});

test("chat(): non-2xx responses throw MovoApiError with status and code", async () => {
  const fetch = fakeFetch(() => jsonResponse({ detail: "invalid_token" }, 401));
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "bad", fetch });
  await assert.rejects(
    () => client.chat({ messages: [{ role: "user", content: "hi" }] }),
    (error) => {
      assert.ok(error instanceof MovoApiError);
      assert.equal(error.status, 401);
      assert.equal(error.code, "invalid_token");
      return true;
    },
  );
});

test("chat(): malformed stream lines throw MovoProtocolError", async () => {
  for (const line of ["not json\n", JSON.stringify({ v: 2, seq: 1, ts: 1, type: "message.delta", text: "x" }) + "\n", JSON.stringify({ v: 1, type: "message.delta" }) + "\n"]) {
    const fetch = fakeFetch(() => streamResponse(line));
    const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", fetch });
    await assert.rejects(
      () => client.chat({ messages: [{ role: "user", content: "hi" }] }),
      (error) => error instanceof MovoProtocolError,
    );
  }
});

test("chat(): onEvent errors abort the stream and propagate", async () => {
  const events = [ev(1, "message.delta", { text: "a" }), ev(2, "run.completed", { reason: "completed" })];
  const fetch = fakeFetch(() => streamResponse(ndjson(events)));
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", fetch });
  await assert.rejects(
    () => client.chat({ messages: [{ role: "user", content: "hi" }], onEvent: () => { throw new Error("listener boom"); } }),
    /listener boom/,
  );
});

test("chat(): invalid arguments fail before any request", async () => {
  const fetch = fakeFetch(() => { throw new Error("should not be called"); });
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", fetch });
  await assert.rejects(() => client.chat({ messages: [] }), MovoConfigError);
  assert.throws(() => createMovoClient({ baseUrl: "http://movo.test", token: "" }), MovoConfigError);
  assert.throws(() => createMovoClient({ baseUrl: "  ", token: "tok" }), MovoConfigError);
});

test("getBusinessAgent(): GET path, auth header and 404 mapping", async () => {
  const agent = { key: "contract-review", name: "合同审查助手", description: "", icon: "", themeId: "", entry: {}, cards: [], status: "active" };
  const fetch = fakeFetch((url) => {
    if (url.endsWith("/business-agents/contract-review")) return jsonResponse(agent);
    return jsonResponse({ detail: { code: "business_agent_not_found", message: "不存在" } }, 404);
  });
  const client = createMovoClient({ baseUrl: "http://movo.test", token: "tok", agentKey: "contract-review", fetch });
  const got = await client.getBusinessAgent();
  assert.deepEqual(got, agent);
  assert.equal(fetch.calls[0].url, "http://movo.test/askai-api/api/business-agents/contract-review");
  assert.equal(fetch.calls[0].init.method, "GET");
  assert.equal(fetch.calls[0].init.headers.Authorization, "Bearer tok");
  await assert.rejects(
    () => client.getBusinessAgent("missing agent/key"),
    (error) => {
      assert.ok(error instanceof MovoApiError);
      assert.equal(error.status, 404);
      assert.equal(error.code, "business_agent_not_found");
      return true;
    },
  );
  assert.equal(fetch.calls[1].url, "http://movo.test/askai-api/api/business-agents/missing%20agent%2Fkey");
});

let failed = 0;
for (const { name, fn } of tests) {
  try {
    await fn();
    console.log(`PASS ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`FAIL ${name}`);
    console.error(error);
  }
}
console.log(`\n${tests.length - failed}/${tests.length} offline SDK tests passed`);
process.exit(failed ? 1 : 0);
