"use client";

import "./globals.css";
import { ErrorScreen } from "@/components/error-screen";

/** The root layout itself failed: this replaces it, so it brings its own
 * <html> and <body>. */
export default function GlobalError({ error }: { error: Error & { digest?: string } }) {
  return (
    <html lang="vi">
      <body className="antialiased">
        <ErrorScreen error={error} />
      </body>
    </html>
  );
}
