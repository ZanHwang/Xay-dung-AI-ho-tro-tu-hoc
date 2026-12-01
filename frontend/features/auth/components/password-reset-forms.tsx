"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight, Check, Eye, EyeOff, MailCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ServerWakeNotice } from "@/components/shared/server-wake-notice";
import { authApi, authErrorMessage } from "../services/auth-api";
import { AuthShell } from "./auth-shell";

/** "Quên mật khẩu": ask for a link by email. */
export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(""); setBusy(true);
    try {
      setSent(await authApi.forgotPassword(email.trim()));
    } catch (err) {
      setError(authErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Lấy lại quyền vào tài khoản.">
      {sent ? (
        <div className="py-8 text-center">
          <span className="mx-auto grid size-14 place-items-center rounded-full" style={{ background: "var(--accent-soft)", color: "var(--accent-strong)" }}>
            <MailCheck />
          </span>
          <h2 className="mt-5">Kiểm tra email</h2>
          <p role="status" className="sub mt-3">{sent}</p>
          <p className="meta mt-3">Link trong thư dùng được 1 lần, trong 30 phút.</p>
          <Link href="/login" className="btn btn-accent btn-block mt-6">Quay lại đăng nhập</Link>
        </div>
      ) : (
        <>
          <h2>Quên mật khẩu</h2>
          <p className="sub mt-2">Nhập email đã đăng ký, TuHoc sẽ gửi link để đặt mật khẩu mới.</p>
          <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-4">
            <label className="lbl">
              Email
              <Input type="email" autoComplete="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} disabled={busy} className="input" placeholder="ban@example.com" />
            </label>
            {error ? <div role="alert" className="error-box"><p>{error}</p></div> : null}
            <Button type="submit" size="lg" disabled={busy} className="w-full">
              {busy ? "Đang gửi..." : "Gửi link đặt lại"} <ArrowRight />
            </Button>
            <ServerWakeNotice />
          </form>
          <p className="auth-switch">Nhớ ra rồi? <Link href="/login">Đăng nhập</Link></p>
        </>
      )}
    </AuthShell>
  );
}

/** The emailed link's secret, read once from the address bar. */
function tokenFromAddress(): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.search).get("token") ?? "";
}

/** "Đặt mật khẩu mới" from the emailed link. */
export function ResetPasswordForm() {
  // Read on the first render in the browser; the page looks the same with or
  // without it until the form is sent, so the server render matches.
  const [token] = useState(tokenFromAddress);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const inFlight = useRef(false);

  // Take the secret out of the address bar (history, screenshots, sharing).
  useEffect(() => {
    if (window.location.search.includes("token=")) window.history.replaceState(null, "", window.location.pathname);
  }, []);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    setError("");
    if (!token) { setError("Link không có mã đặt lại. Hãy mở đúng link trong email, hoặc yêu cầu link mới."); return; }
    if (password.length < 8) { setError("Mật khẩu cần ít nhất 8 ký tự."); return; }
    if (password !== confirm) { setError("Mật khẩu nhập lại chưa khớp."); return; }
    inFlight.current = true; setBusy(true);
    try {
      await authApi.resetPassword(token, password);
      setPassword(""); setConfirm(""); setDone(true);
    } catch (err) {
      setError(authErrorMessage(err));
    } finally {
      inFlight.current = false; setBusy(false);
    }
  }

  return (
    <AuthShell title="Đặt mật khẩu mới.">
      {done ? (
        <div className="py-8 text-center">
          <span className="mx-auto grid size-14 place-items-center rounded-full" style={{ background: "var(--accent-soft)", color: "var(--accent-strong)" }}>
            <Check />
          </span>
          <h2 className="mt-5">Đã đặt mật khẩu mới</h2>
          <p role="status" className="sub mt-3">Các phiên đăng nhập cũ trên mọi máy đã kết thúc. Hãy đăng nhập lại bằng mật khẩu mới.</p>
          <Link href="/login" className="btn btn-accent btn-block mt-6">Đến trang đăng nhập</Link>
        </div>
      ) : (
        <>
          <h2>Đặt mật khẩu mới</h2>
          <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-4">
            <div>
              <label className="lbl" htmlFor="reset-password">Mật khẩu mới</label>
              <span className="pw">
                <Input id="reset-password" type={visible ? "text" : "password"} autoComplete="new-password" required minLength={8} maxLength={100} value={password} onChange={(event) => setPassword(event.target.value)} disabled={busy} className="input" placeholder="Ít nhất 8 ký tự" />
                <button type="button" aria-label={visible ? "Ẩn mật khẩu" : "Hiện mật khẩu"} aria-pressed={visible} onClick={() => setVisible((current) => !current)}>
                  {visible ? <EyeOff className="size-5" /> : <Eye className="size-5" />}
                </button>
              </span>
            </div>
            <label className="lbl">
              Nhập lại mật khẩu mới
              <Input type={visible ? "text" : "password"} autoComplete="off" required maxLength={100} value={confirm} onChange={(event) => setConfirm(event.target.value)} disabled={busy} className="input" />
            </label>
            {error ? (
              <div role="alert" className="error-box">
                <p>{error}</p>
                {/(hết hạn|đã dùng|link mới)/.test(error) ? <p className="mt-2"><Link href="/forgot-password">Yêu cầu link mới</Link></p> : null}
              </div>
            ) : null}
            <Button type="submit" size="lg" disabled={busy} className="w-full">
              {busy ? "Đang lưu..." : "Lưu mật khẩu mới"} <ArrowRight />
            </Button>
            <ServerWakeNotice />
          </form>
        </>
      )}
    </AuthShell>
  );
}
