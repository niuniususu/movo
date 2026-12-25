#!/usr/bin/env node
// Real-service self-test for the MOVO SDK against the normalized event API v1.
//
//   MOVO_TOKENS_FILE=D:\movo-poc\poc\tokens.json node test/selftest.mjs
//   # or: MOVO_TOKEN=... node test/selftest.mjs
//
// Optional:
//   MOVO_BASE_URL          default http://localhost:3000
//   MOVO_AGENT_KEY         default contract-review
//   MOVO_CREDENTIALS_FILE  credentials.json; used to re-login when the token is expired (401)
//   MOVO_SELFTEST_PROMPT   overrides the chat prompt
//
// The script never prints the token. Exit code 0 means every assertion passed.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createMovoClient, MovoApiError } from "../dist/index.js";

const BASE_URL = (process.env.MOVO_BASE_URL || "http://localhost:3000").replace(/\/+$/, "");
const AGENT_KEY = process.env.MOVO_AGENT_KEY || "contract-review";
const PROMPT = process.env.MOVO_SELFTEST_PROMPT || "请用一句话说明合同审查通常关注什么（不超过60字），不要调用工具。";
const KNOWN_TYPES = new Set([
  "message.delta", "message.done", "tool.call", "artifact.created",
  "approval.required", "question.asked", "run.completed", "run.cancelled", "run.failed",
]);

function readJson(file) {
  return JSON.parse(readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function originOf(baseUrl) {
  return baseUrl.replace(/\/+$/, "").replace(/\/askai-api$/, "");
}

async function login() {
  const credentialsFile = process.env.MOVO_CREDENTIALS_FILE;
  if (!credentialsFile) return "";
  const creds = readJson(credentialsFile);
  const tokensFile = process.env.MOVO_TOKENS_FILE;
  const mainId = tokensFile ? readJson(tokensFile).mainId : "";
  const response = await fetch(`${originOf(BASE_URL)}/askai-api/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: creds.employeeUsername,
      password: creds.employeePassword,
      ...(mainId ? { mainId } : {}),
    }),
  });
  if (!response.ok) throw new Error(`user login failed with HTTP ${response.status}`);
  const body = await response.json();
  const token = body?.data?.token || body?.token || "";
  if (!token) throw new Error("user login response did not contain a token");
  console.log(`[selftest] token expired -> re-logged in as ${creds.employeeUsername}`);
  return token;
}

async function run(token) {
  const client = createMovoClient({ baseUrl: BASE_URL, token, agentKey: AGENT_KEY });
  console.log(`[selftest] apiBase=${client.apiBase} agentKey=${AGENT_KEY}`);

  // 1. Public business-agent info: 200 for the published agent.
  const info = await client.getBusinessAgent();
  assert.equal(info.key, AGENT_KEY, "public agent key");
  assert.equal(info.status, "active", "public agent status");
  assert.deepEqual(
    Object.keys(info).sort(),
    ["cards", "description", "entry", "icon", "key", "name", "status", "themeId"],
    "public agent fields",
  );
  assert.equal(typeof info.name, "string");
  assert.equal(typeof info.description, "string");
  assert.ok(info.entry && typeof info.entry === "object");
  assert.ok(Array.isArray(info.cards));
  console.log(`[selftest] GET public agent OK: ${info.name} / ${info.description} / cards=${info.cards.length} / entry keys=${Object.keys(info.entry).join(",")}`);

  // 2. Unknown / unpublished agent: 404 business_agent_not_found.
  const missingKey = `${AGENT_KEY}-missing-${Date.now()}`;
  await assert.rejects(
    () => client.getBusinessAgent(missingKey),
    (error) => {
      assert.ok(error instanceof MovoApiError, "404 must be a MovoApiError");
      assert.equal(error.status, 404);
      assert.equal(error.code, "business_agent_not_found");
      return true;
    },
  );
  console.log(`[selftest] GET unknown agent ${missingKey} -> 404 business_agent_not_found OK`);

  // 3. Normalized v1 stream.
  const received = [];
  const started = Date.now();
  const result = await client.chat({
    messages: [{ role: "user", content: PROMPT }],
    onEvent: (event) => {
      received.push(event);
    },
  });
  const elapsedMs = Date.now() - started;
  const events = result.events;

  assert.ok(events.length >= 3, `expected at least 3 events, got ${events.length}`);
  assert.deepEqual(received, events, "onEvent must receive every event in the same order as the result");
  assert.equal(result.status, "completed", "run status");
  assert.ok(result.terminal, "terminal event");
  assert.equal(result.terminal.type, "run.completed", "terminal type");
  assert.equal(events[events.length - 1].type, "run.completed", "terminal event must be last");
  assert.equal(events.filter((event) => ["run.completed", "run.cancelled", "run.failed"].includes(event.type)).length, 1, "exactly one terminal event");

  let previousTs = 0;
  events.forEach((event, index) => {
    assert.equal(event.v, 1, `event #${index + 1} v`);
    assert.equal(event.seq, index + 1, `event #${index + 1} seq must be 1..N`);
    assert.ok(Number.isFinite(event.ts) && event.ts > 0, `event #${index + 1} ts`);
    assert.ok(event.ts >= previousTs, `event #${index + 1} ts must not go backwards`);
    previousTs = event.ts;
    assert.ok(KNOWN_TYPES.has(event.type), `event #${index + 1} type ${event.type} is not part of the v1 contract`);
  });

  const deltas = events.filter((event) => event.type === "message.delta");
  const dones = events.filter((event) => event.type === "message.done");
  assert.ok(deltas.length > 0, "expected at least one message.delta");
  assert.ok(dones.length > 0, "expected at least one message.done");
  const lastDone = dones[dones.length - 1];
  const doneIndex = events.indexOf(lastDone);
  const lastDeltaIndex = events.indexOf(deltas[deltas.length - 1]);
  assert.ok(lastDeltaIndex < doneIndex, "message.delta must precede the closing message.done");
  assert.equal(result.text, lastDone.text, "result.text must equal the authoritative final message.done.text");
  assert.ok(result.text.trim().length >= 8, "final text must not be empty");
  const tailDeltas = events.slice(doneIndex + 1).filter((event) => event.type === "message.delta");
  assert.equal(tailDeltas.length, 0, "no message.delta may follow the final message.done");

  // The deltas of the final message (since the previous message.done) should
  // add up to its authoritative text; a non-streamed message may have none.
  const previousDoneIndex = dones.length > 1 ? events.indexOf(dones[dones.length - 2]) : -1;
  const finalDeltas = events
    .slice(previousDoneIndex + 1, doneIndex)
    .filter((event) => event.type === "message.delta")
    .map((event) => event.text)
    .join("");
  const deltaMatch = finalDeltas.length === 0 || finalDeltas === lastDone.text;
  assert.ok(deltaMatch, "final message deltas must add up to message.done.text");

  // Tool calls, when present, must pair started -> completed with the same callId.
  const startedCalls = new Map();
  for (const event of events.filter((item) => item.type === "tool.call")) {
    assert.ok(event.callId, "tool.call requires callId");
    assert.ok(event.name, "tool.call requires name");
    assert.ok(event.status === "started" || event.status === "completed", "tool.call status");
    if (event.status === "started") {
      assert.ok(!startedCalls.has(event.callId), `duplicate tool start ${event.callId}`);
      startedCalls.set(event.callId, event);
    } else {
      assert.ok(startedCalls.has(event.callId), `tool completion without start ${event.callId}`);
      startedCalls.delete(event.callId);
    }
  }
  assert.equal(startedCalls.size, 0, "every started tool call must complete");
  for (const event of events.filter((item) => item.type === "artifact.created")) {
    assert.ok(event.artifact && typeof event.artifact === "object", "artifact.created requires artifact");
  }

  assert.ok(result.conversationId, "X-Conversation-Id header");
  assert.ok(result.messageId, "X-Message-Id header");

  console.log(`[selftest] stream OK in ${elapsedMs}ms: ${events.length} events, ${deltas.length} deltas, ${dones.length} message.done, ${events.filter((e) => e.type === "tool.call").length} tool.call, ${events.filter((e) => e.type === "artifact.created").length} artifact.created`);
  const counts = {};
  for (const event of events) counts[event.type] = (counts[event.type] || 0) + 1;
  console.log(`[selftest] event counts: ${JSON.stringify(counts)}`);
  console.log(`[selftest] conversationId=${result.conversationId} messageId=${result.messageId}`);
  console.log(`[selftest] final text (message.done #${dones.length}):\n${result.text}`);
  console.log(`[selftest] final message deltas match message.done.text: ${finalDeltas.length > 0 ? deltaMatch : "n/a (non-streamed)"}`);
  return { events, result };
}

async function main() {
  let token = (process.env.MOVO_TOKEN || "").trim();
  if (!token && process.env.MOVO_TOKENS_FILE) {
    token = (readJson(process.env.MOVO_TOKENS_FILE).userToken || "").trim();
  }
  if (!token) {
    console.error("No token: set MOVO_TOKEN or MOVO_TOKENS_FILE (JSON with userToken).");
    process.exit(2);
  }
  let outcome;
  try {
    outcome = await run(token);
  } catch (error) {
    if (error instanceof MovoApiError && error.status === 401) {
      const fresh = await login();
      if (!fresh) throw error;
      outcome = await run(fresh);
    } else {
      throw error;
    }
  }
  console.log(`\n[selftest] PASS agentKey=${AGENT_KEY} events=${outcome.events.length} status=${outcome.result.status} textLength=${outcome.result.text.length}`);
}

main().catch((error) => {
  console.error("[selftest] FAIL");
  console.error(error);
  process.exit(1);
});
