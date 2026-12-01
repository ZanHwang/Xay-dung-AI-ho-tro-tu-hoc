"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, BookOpen, Check } from "lucide-react";
import { WakeServer } from "@/components/shared/server-wake-notice";

/** The frame of the sign-in pages: back link, notebook cover, form card. */
export function AuthShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="auth-page">
      <WakeServer />
      <div className="auth-shell">
        <Link href="/" className="back-link">
          <ArrowLeft className="size-4" /> Trang giới thiệu
        </Link>
        <div className="auth-wrap">
          <aside className="auth-cover cover-emerald">
            <div className="brand">
              <span className="brand-mark" aria-hidden="true">
                <BookOpen className="size-4" />
              </span>
              <span>TuHoc</span>
            </div>
            <div className="nhan-vo">
              <h1 className="name">{title}</h1>
            </div>
            <ul>
              {["Sắp xếp tài liệu theo môn", "Lưu và tiếp tục cuộc hội thoại", "Luyện quiz và xem lại kiến thức"].map((text) => (
                <li key={text}>
                  <Check className="size-4" aria-hidden="true" />
                  {text}
                </li>
              ))}
            </ul>
          </aside>
          <section className="panel auth-card">{children}</section>
        </div>
      </div>
    </main>
  );
}
