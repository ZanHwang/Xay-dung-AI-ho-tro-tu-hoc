import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_ERROR, INVALID_INPUT, errorMessage, validationMessage } from "./api-errors";
import { AUTH_TOKEN_KEY, moveLegacyToken } from "./http-client";

function memoryStore(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
  };
}

test("a token from the per-tab store moves to the shared one, once", () => {
  const shared = memoryStore();
  const perTab = memoryStore({ [AUTH_TOKEN_KEY]: "old-tab-token" });
  moveLegacyToken(shared, perTab);
  assert.equal(shared.getItem(AUTH_TOKEN_KEY), "old-tab-token");
  assert.equal(perTab.getItem(AUTH_TOKEN_KEY), null);
});

test("a shared token already there is kept; the per-tab leftover is dropped", () => {
  const shared = memoryStore({ [AUTH_TOKEN_KEY]: "newer" });
  const perTab = memoryStore({ [AUTH_TOKEN_KEY]: "older" });
  moveLegacyToken(shared, perTab);
  assert.equal(shared.getItem(AUTH_TOKEN_KEY), "newer");
  assert.equal(perTab.getItem(AUTH_TOKEN_KEY), null);
});

test("nothing to move leaves both stores alone", () => {
  const shared = memoryStore();
  const perTab = memoryStore();
  moveLegacyToken(shared, perTab);
  assert.equal(shared.data.size + perTab.data.size, 0);
});

test("the server's own message is shown as it is", () => {
  assert.equal(errorMessage({ detail: "Không tìm thấy môn học." }), "Không tìm thấy môn học.");
  assert.equal(errorMessage({ message: "Lỗi khác" }), "Lỗi khác");
  assert.equal(errorMessage(null), DEFAULT_ERROR);
  assert.equal(errorMessage({ detail: [] }), INVALID_INPUT);
});

test("validation errors (422) read in Vietnamese", () => {
  const detail = [{
    type: "value_error", loc: ["body", "email"],
    msg: "value is not a valid email address: An email address must have an @-sign.",
  }];
  assert.equal(errorMessage({ detail }), "Địa chỉ email không hợp lệ.");
  assert.equal(
    validationMessage({ type: "string_too_short", loc: ["body", "password"], msg: "String should have at least 6 characters", ctx: { min_length: 6 } }),
    "Mật khẩu cần ít nhất 6 ký tự.",
  );
  assert.equal(
    validationMessage({ type: "string_too_long", loc: ["body", "full_name"], ctx: { max_length: 255 } }),
    "Họ tên dài tối đa 255 ký tự.",
  );
  assert.equal(validationMessage({ type: "missing", loc: ["body", "email"], msg: "Field required" }), "Thiếu email.");
  assert.equal(validationMessage({ type: "value_error", msg: "Value error, Câu hỏi quá dài." }), "Câu hỏi quá dài.");
  assert.equal(validationMessage({ type: "int_parsing", loc: ["body", "x"], msg: "Input should be a valid integer" }), INVALID_INPUT);
});
