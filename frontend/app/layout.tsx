import type { Metadata } from "next";
import "./globals.css";
import { ThemeProvider } from "@/components/theme-provider";

export const metadata: Metadata = {
  title: "TuHoc — Học từ tài liệu của bạn",
  description:
    "Tạo môn học, đẩy tài liệu, hỏi đáp trực tiếp trên tài liệu, làm quiz và chấm tự luận theo barem.",
  icons: {
    icon: "/favicon.svg",
    shortcut: "/favicon.svg",
  },
};

// Alegreya Sans (whole UI) + Patrick Hand (notebook labels and red-pen
// scores), Vietnamese subset included. In the served <head> so text is drawn
// in them from the start (display=swap: system-ui until they arrive, never
// invisible text). KaTeX's stylesheet loads with the math renderer instead
// (features/tutor/components/markdown-renderer.tsx).
const FONT_STYLESHEET =
  "https://fonts.googleapis.com/css2?family=Alegreya+Sans:wght@400;500;700;800&family=Patrick+Hand&display=swap";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="vi" suppressHydrationWarning>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link rel="stylesheet" href={FONT_STYLESHEET} />
      </head>
      <body className="antialiased">
        <ThemeProvider>{children}</ThemeProvider>
      </body>
    </html>
  );
}
