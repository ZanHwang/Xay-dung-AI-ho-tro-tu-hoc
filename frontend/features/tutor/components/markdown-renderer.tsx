"use client";

import { useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
// Loaded with this chunk only (see markdown-content.tsx), not on every page.
// mhchem adds \ce{} and \pu{} (chemistry) to the KaTeX rehype-katex uses -
// one KaTeX in the app (package.json pins the version rehype-katex has).
import "katex/contrib/mhchem";
import "katex/dist/katex.min.css";
import { prepareMarkdown } from "../services/math-text";

export type MarkdownContentProps = {
  children: string;
  className?: string;
  allowImages?: boolean;
  /** A line inside a button or a sentence (quiz options): paragraphs become spans. */
  inline?: boolean;
};

// The text is made drawable first (services/math-text.ts): \(..\)/\[..\]
// become $/$$, a "$" that is not maths (prices, code variables) stays text,
// Vietnamese words inside a formula go in \text{}, and commands KaTeX lacks
// are rewritten - everywhere this component is used (chat, reading, "Học",
// exam results, quizzes).
export default function MarkdownRenderer({ children, className, allowImages = true, inline = false }: MarkdownContentProps) {
  const components = useMemo(
    () =>
      ({
        // Keep table/text readable inside chat bubbles
        p: ({ children: c }) => (inline ? <span>{c}</span> : <p className="my-1.5 leading-6">{c}</p>),
        ul: ({ children: c }) => <ul className="my-1.5 list-disc pl-5 space-y-0.5">{c}</ul>,
        ol: ({ children: c }) => <ol className="my-1.5 list-decimal pl-5 space-y-0.5">{c}</ol>,
        code: ({ className: codeClass, children: c }) => {
          const isBlock = !codeClass;
          return isBlock ? (
            <pre className="my-2 overflow-x-auto rounded-lg bg-muted p-3 text-xs">
              <code>{c}</code>
            </pre>
          ) : (
            <code className="rounded bg-muted px-1 py-0.5 text-[0.85em]">{c}</code>
          );
        },
      }) satisfies Components,
    [inline]
  );

  if (!children?.trim()) {
    return inline ? <span className={className}>{children}</span> : <p className="whitespace-pre-wrap break-words text-sm leading-6">{children}</p>;
  }

  const normalized = prepareMarkdown(children);
  const Wrapper = inline ? "span" : "div";

  return (
    <Wrapper className={inline ? className : `text-sm ${className ?? ""}`}>
      <ReactMarkdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[[rehypeKatex, { strict: "ignore" }]]}
        disallowedElements={allowImages ? undefined : ["img"]}
        components={components}
      >
        {normalized}
      </ReactMarkdown>
    </Wrapper>
  );
}
