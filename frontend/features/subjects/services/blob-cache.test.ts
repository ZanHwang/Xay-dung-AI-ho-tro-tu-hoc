import assert from "node:assert/strict";
import { test } from "node:test";
import { createBlobCache } from "./blob-cache";

const blob = (bytes: number) => new Blob([new Uint8Array(bytes)]);

test("a file kept is returned without downloading again", () => {
  const cache = createBlobCache(100);
  const file = blob(40);
  cache.set("a", file);
  assert.equal(cache.get("a"), file);
  assert.equal(cache.get("b"), undefined);
});

test("over the limit, the least recently used files go first", () => {
  const cache = createBlobCache(100);
  cache.set("a", blob(40));
  cache.set("b", blob(40));
  cache.get("a"); // a is now used more recently than b
  cache.set("c", blob(40));
  assert.equal(cache.get("b"), undefined);
  assert.ok(cache.get("a") && cache.get("c"));
  assert.equal(cache.size(), 80);
});

test("a file bigger than the whole limit is not kept", () => {
  const cache = createBlobCache(100);
  cache.set("a", blob(40));
  cache.set("huge", blob(101));
  assert.equal(cache.get("huge"), undefined);
  assert.ok(cache.get("a"));
});

test("deleting (document removed or reprocessed) drops it; setting again replaces it", () => {
  const cache = createBlobCache(100);
  cache.set("a", blob(40));
  cache.delete("a");
  assert.equal(cache.get("a"), undefined);
  assert.equal(cache.size(), 0);
  cache.set("b", blob(30));
  cache.set("b", blob(50));
  assert.equal(cache.size(), 50);
});
