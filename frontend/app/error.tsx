"use client";

import { ErrorScreen } from "@/components/error-screen";

/** A page that throws while drawing (any route under the root layout). */
export default function ErrorPage({ error }: { error: Error & { digest?: string } }) {
  return <ErrorScreen error={error} />;
}
