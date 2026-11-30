"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { BookOpen } from "lucide-react";
import { LearningWorkspace } from "@/features/workspace/components/learning-workspace";
import { authApi, authErrorMessage, type UserProfile } from "../services/auth-api";
import { reviewStore } from "@/features/reviews/services/review-store";
import { dashboardStore } from "@/features/dashboard/services/dashboard-store";
import { ServerWakeNotice } from "@/components/shared/server-wake-notice";
import { clearSavedConversations } from "@/features/tutor/services/conversation-store";
import { clearSavedQuizzes } from "@/features/quiz/services/quiz-store";
import { onSessionLost, type SessionLoss } from "@/services/http-client";

const LOSS_TEXT: Record<SessionLoss, string> = {
  expired: "Phiên đăng nhập đã hết hạn. Hãy đăng nhập lại - nội dung bạn đang gõ vẫn còn trên trang này.",
  "signed-out": "Bạn đã đăng xuất ở một tab khác.",
};

export function UserWorkspace() {
  const router = useRouter();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // Set when the session ends while the app is open: the page stays as it
  // is under a notice, instead of jumping to /login and losing unsent work.
  const [lost, setLost] = useState<SessionLoss | null>(null);

  useEffect(() => onSessionLost(setLost), []);

  useEffect(() => {
    let disposed = false;

    authApi.current()
      .then((profile) => {
        if (disposed) return;
        if (!profile) {
          router.replace("/login");
        } else {
          setUser(profile);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!disposed) {
          setError(authErrorMessage(err));
          setLoading(false);
        }
      });

    return () => { disposed = true; };
  }, [router]);

  async function logout() {
    try {
      await authApi.logout();
      // logout() is a client-side route change (router.replace), not a full
      // page reload - these module-level caches would otherwise survive
      // into the next account's session and briefly show the previous
      // account's numbers (due reviews, dashboard stats) until something
      // happens to call refresh().
      reviewStore.reset();
      dashboardStore.reset();
      // The account's chats and quizzes saved in this browser go too: the
      // server keeps them, and a shared computer should not.
      if (user) {
        try {
          clearSavedConversations(window.localStorage, user.id);
          clearSavedQuizzes(window.localStorage, user.id);
        } catch {
          // storage blocked: nothing was saved there either
        }
      }
      router.replace("/");
    } catch (err) {
      setError(authErrorMessage(err));
    }
  }

  if (loading) {
    return (
      <main className="boot">
        <span className="brand-mark" aria-hidden="true"><BookOpen className="size-4" /></span>
        <p role="status">Đang mở không gian học tập...</p>
        <ServerWakeNotice />
      </main>
    );
  }

  if (!user) {
    return (
      <main className="boot">
        <p role={error ? "alert" : "status"} className="err">
          {error || "Không thể xác thực người dùng."}
        </p>
        <Link href="/login" className="btn btn-outline">
          Về trang đăng nhập
        </Link>
      </main>
    );
  }

  return (
    <>
      {error ? (
        <p role="alert" className="error-box" style={{ margin: 0, textAlign: "center" }}>
          {error}
        </p>
      ) : null}
      {lost ? (
        <div role="alert" className="error-box" style={{ margin: 0, textAlign: "center", display: "flex", gap: "0.75rem", justifyContent: "center", alignItems: "center", flexWrap: "wrap" }}>
          <p>{LOSS_TEXT[lost]}</p>
          <Link href="/login" className="btn btn-outline">Đăng nhập lại</Link>
        </div>
      ) : null}
      <LearningWorkspace user={user} onLogout={() => void logout()} />
    </>
  );
}
