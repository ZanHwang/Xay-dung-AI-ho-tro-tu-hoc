import assert from "node:assert/strict";
import { test } from "node:test";
import { authApi } from "./auth-api";

test("forgot password posts only the email and returns the server's sentence", async (t) => {
  t.mock.method(globalThis, "fetch", async (input: string, options: RequestInit) => {
    assert.match(input, /\/auth\/forgot-password$/);
    assert.equal(options.method, "POST");
    assert.deepEqual(JSON.parse(options.body as string), { email: "hoc@example.com" });
    return Response.json({ message: "Nếu email này có tài khoản TuHoc, bạn sẽ nhận được thư." });
  });
  assert.equal(await authApi.forgotPassword("hoc@example.com"), "Nếu email này có tài khoản TuHoc, bạn sẽ nhận được thư.");
});

test("reset password posts the link's secret and the new password", async (t) => {
  t.mock.method(globalThis, "fetch", async (input: string, options: RequestInit) => {
    assert.match(input, /\/auth\/reset-password$/);
    assert.deepEqual(JSON.parse(options.body as string), { token: "bi-mat", new_password: "matkhau-moi-1" });
    return Response.json({ message: "Đã đặt mật khẩu mới. Hãy đăng nhập lại." });
  });
  assert.equal(await authApi.resetPassword("bi-mat", "matkhau-moi-1"), "Đã đặt mật khẩu mới. Hãy đăng nhập lại.");
});

test("an expired link's reason reaches the page", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json(
    { detail: "Link đặt lại mật khẩu không đúng, đã dùng rồi hoặc đã hết hạn. Hãy yêu cầu link mới." }, { status: 400 },
  ));
  await assert.rejects(authApi.resetPassword("cu", "matkhau-moi-1"), /đã hết hạn/);
});
