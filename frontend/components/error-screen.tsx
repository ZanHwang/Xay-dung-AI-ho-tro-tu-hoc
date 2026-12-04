"use client";

import { useEffect } from "react";

/** What a learner sees when a page fails to draw (app/error.tsx,
 * app/global-error.tsx): a sentence in Vietnamese and a way out, not a blank
 * page or the framework's English message. */
export function ErrorScreen({ error }: { error: Error & { digest?: string } }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main role="alert" style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
      <div className="panel" style={{ maxWidth: 440, textAlign: "center" }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: "0 0 8px" }}>Đã có lỗi khi hiển thị trang</h1>
        <p style={{ margin: "0 0 18px", color: "var(--ink-2)" }}>
          Dữ liệu của bạn vẫn còn. Hãy tải lại trang; nếu vẫn lỗi, quay về trang chủ rồi mở lại.
        </p>
        <div style={{ display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>
          <button type="button" className="btn btn-accent" onClick={() => window.location.reload()}>
            Tải lại trang
          </button>
          {/* A full page load on purpose: <Link> would keep the app state that just failed. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="btn btn-outline" href="/">Về trang chủ</a>
        </div>
      </div>
    </main>
  );
}
