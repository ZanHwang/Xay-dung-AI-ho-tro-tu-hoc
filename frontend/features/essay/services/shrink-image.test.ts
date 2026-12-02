import assert from "node:assert/strict";
import { test } from "node:test";
import { MAX_BYTES, shrinkImage, shrinkPlan } from "./shrink-image";

test("small photos, like those saved from Messenger or Zalo, are sent untouched", () => {
  assert.equal(shrinkPlan(1280, 1706, 300_000), null);
  assert.equal(shrinkPlan(2048, 1536, MAX_BYTES), null);
});

test("a large photo is brought down to 2048 px on its long side, keeping its shape", () => {
  assert.deepEqual(shrinkPlan(3000, 4000, 4_000_000), { width: 1536, height: 2048 });
  assert.deepEqual(shrinkPlan(4000, 3000, 900_000), { width: 2048, height: 1536 });
  // not too wide but a heavy file: re-encoded at the same size
  assert.deepEqual(shrinkPlan(1800, 2000, 3_000_000), { width: 1800, height: 2000 });
  assert.equal(shrinkPlan(0, 100, 5_000_000), null);
});

test("a PDF, or a browser that cannot decode images, keeps the original file", async () => {
  const pdf = new File(["%PDF-"], "de.pdf", { type: "application/pdf" });
  assert.equal(await shrinkImage(pdf), pdf);
  const photo = new File(["jpg"], "bai.jpg", { type: "image/jpeg" });
  assert.equal(await shrinkImage(photo), photo); // no createImageBitmap / document under node
});
