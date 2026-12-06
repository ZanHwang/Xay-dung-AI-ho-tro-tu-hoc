"use client";

import { lazy, Suspense } from "react";
import type { MarkdownContentProps } from "./markdown-renderer";

// react-markdown, remark-math, rehype-katex and KaTeX (with its CSS) weigh
// ~450 KB and only answers, lessons and exam results need them: they load on
// first use instead of with the app. Until then the text shows as it is.
const MarkdownRenderer = lazy(() => import("./markdown-renderer"));

export function MarkdownContent(props: MarkdownContentProps) {
  const fallback = props.inline
    ? <span className={props.className}>{props.children}</span>
    : <div className={props.className} style={{ whiteSpace: "pre-wrap" }}>{props.children}</div>;
  return (
    <Suspense fallback={fallback}>
      <MarkdownRenderer {...props} />
    </Suspense>
  );
}
