import assert from "node:assert/strict";
import { test } from "node:test";
import { splitEvents } from "./sse";

test("complete frames become events; the unfinished tail waits for more text", () => {
  const { events, rest } = splitEvents(
    'event: start\ndata: {"conversation_id": "c1"}\n\nevent: delta\ndata: {"text": "Xin "}\n\nevent: delta\ndata: {"te',
  );
  assert.deepEqual(events, [
    { event: "start", data: { conversation_id: "c1" } },
    { event: "delta", data: { text: "Xin " } },
  ]);
  assert.equal(rest, 'event: delta\ndata: {"te');

  const next = splitEvents(`${rest}xt": "chào"}\n\n`);
  assert.deepEqual(next.events, [{ event: "delta", data: { text: "chào" } }]);
  assert.equal(next.rest, "");
});

test("Windows line endings and malformed frames", () => {
  const { events } = splitEvents('event: done\r\ndata: {"ok": true}\r\n\r\nevent: delta\ndata: not json\n\n');
  assert.deepEqual(events, [{ event: "done", data: { ok: true } }]);
});
