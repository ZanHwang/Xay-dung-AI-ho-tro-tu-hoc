import assert from "node:assert/strict";
import { test } from "node:test";
import { examApi } from "./exam-api";

test("the exam screen explains a missing route from an older backend", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json({ detail: "Not Found" }, { status: 404 }));
  await assert.rejects(examApi.history(), {
    status: 404,
    message: "Phiên bản máy chủ đang kết nối chưa có tính năng chấm bài.",
  });
});

test("personal exam uploads use multipart with every image in the selected order", async (t) => {
  const exam = new File(["pdf"], "de.pdf", { type: "application/pdf" });
  const first = new File(["png"], "trang-1.png", { type: "image/png" });
  const second = new File(["jpg"], "trang-2.jpg", { type: "image/jpeg" });
  const official = new File(["key"], "dap-an.pdf", { type: "application/pdf" });
  const request = t.mock.method(globalThis, "fetch", async (input: string, options: RequestInit) => {
    assert.match(input, /\/exams\/submissions$/);
    assert.equal(options.method, "POST");
    assert.equal(new Headers(options.headers).has("Content-Type"), false);
    assert.ok(options.body instanceof FormData);
    assert.equal((options.body.get("exam_files") as File).name, exam.name);
    assert.deepEqual(options.body.getAll("answer_files").map((item) => (item as File).name), [first.name, second.name]);
    assert.equal((options.body.get("official_files") as File).name, official.name);
    return Response.json({ id: "personal" }, { status: 201 });
  });
  assert.equal((await examApi.personal([exam], [first, second], [official])).id, "personal");
  assert.equal(request.mock.callCount(), 1);
});

test("a paper's mistakes are asked of its own submission (P1)", async (t) => {
  t.mock.method(globalThis, "fetch", async (input: string) => {
    assert.match(input, /\/exams\/submissions\/abc\/mistakes$/);
    return Response.json({ ready: false, items: [{ question_id: "2", topic: "Tích phân", error_type: "tinh_toan", summary: "", times: 3 }] });
  });
  const data = await examApi.paperMistakes("abc");
  assert.equal(data.ready, false);
  assert.equal(data.items[0].times, 3);
});
