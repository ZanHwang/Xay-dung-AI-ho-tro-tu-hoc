"use client";

import { lazy, Suspense } from "react";
import type { MathTextProps } from "./math-text-renderer";

// KaTeX loads on first use (as markdown-content.tsx); until then the text shows as it is.
const MathTextRenderer = lazy(() => import("./math-text-renderer"));

export function MathText(props: MathTextProps) {
  return (
    <Suspense fallback={<div className={props.className} style={{ whiteSpace: "pre-wrap" }}>{props.children}</div>}>
      <MathTextRenderer {...props} />
    </Suspense>
  );
}
