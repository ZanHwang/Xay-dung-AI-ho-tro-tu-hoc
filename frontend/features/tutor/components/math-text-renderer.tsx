"use client";

import { useMemo } from "react";
import katex from "katex";
// \ce{} / \pu{} for chemistry, on the same KaTeX (see markdown-renderer.tsx).
import "katex/contrib/mhchem";
import "katex/dist/katex.min.css";
import { mathParts } from "../services/math-text";

export type MathTextProps = { children: string; className?: string };

/** Plain text with its formulas drawn - no Markdown, so a page reading keeps
 * its lines, "1.", "-" and "*" exactly as read (exam readings, plan S4). */
export default function MathTextRenderer({ children, className }: MathTextProps) {
  const parts = useMemo(() => mathParts(children), [children]);
  return (
    <div className={className} style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
      {parts.map((part, index) => part.kind === "text" ? (
        <span key={index}>{part.text}</span>
      ) : (
        <span
          key={index}
          // KaTeX output: built from the text by KaTeX itself, which escapes it
          dangerouslySetInnerHTML={{
            __html: katex.renderToString(part.tex, { displayMode: part.display, throwOnError: false, strict: "ignore" }),
          }}
        />
      ))}
    </div>
  );
}
