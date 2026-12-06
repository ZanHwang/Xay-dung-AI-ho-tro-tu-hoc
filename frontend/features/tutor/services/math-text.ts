/**
 * Text written by the AI (answers, quizzes, page readings) before its
 * formulas are drawn with KaTeX - plan S4, 06/12/2026. A probe of 33 samples
 * by subject (formula-probe, 06/12) found what broke:
 *  - a "$" that is not maths: prices ("$5 và $10"), PHP / shell variables
 *    ("$x và $y") were drawn as one formula, the words lost;
 *  - Vietnamese words inside a formula ("\frac{quãng đường}{thời gian}") lost
 *    their spaces and were set in italics;
 *  - MathJax / LaTeX commands KaTeX lacks: \begin{align}, \require{...},
 *    siunitx units (\SI, \si, \qty, \unit, \num);
 *  - "2*3*4" read as italics by Markdown.
 * (\ce and \pu come from the mhchem extension, loaded with the renderers.)
 */

export type MathPart = { kind: "text"; text: string } | { kind: "math"; tex: string; display: boolean };

/** \(..\) and \[..\] written as $..$ and $$..$$ (remark-math knows only those). */
export function normalizeDelimiters(text: string): string {
  return text
    .replace(/\\\[([\s\S]*?)\\\]/g, (_m, tex: string) => `$$${tex}$$`)
    .replace(/\\\(([\s\S]*?)\\\)/g, (_m, tex: string) => `$${tex}$`);
}

const isSpace = (ch: string | undefined) => ch === undefined || /\s/.test(ch);

/**
 * Text and formulas, by the rule Pandoc uses for "$": a formula opens with a
 * "$" followed by a non-space and closes with a "$" preceded by a non-space
 * and not followed by a digit. Any other "$" is just a dollar sign. "$$...$$"
 * is a formula on its own line. "\$" stays a dollar sign.
 */
export function splitMath(text: string): MathPart[] {
  const parts: MathPart[] = [];
  let plain = "";
  let at = 0;
  const flush = () => { if (plain) parts.push({ kind: "text", text: plain }); plain = ""; };
  while (at < text.length) {
    const ch = text[at];
    if (ch === "\\" && text[at + 1] === "$") { plain += "$"; at += 2; continue; }
    if (ch !== "$") { plain += ch; at += 1; continue; }
    if (text[at + 1] === "$") {
      const end = text.indexOf("$$", at + 2);
      if (end > at + 2) {
        flush();
        parts.push({ kind: "math", tex: text.slice(at + 2, end), display: true });
        at = end + 2;
        continue;
      }
      plain += "$$"; at += 2; continue;
    }
    let close = -1;
    if (!isSpace(text[at + 1])) {
      for (let look = at + 1; look < text.length; look += 1) {
        if (text[look] === "\\") { look += 1; continue; }
        if (text[look] === "\n" && text[look + 1] === "\n") break; // not across paragraphs
        if (text[look] === "$" && !isSpace(text[look - 1]) && !/\d/.test(text[look + 1] ?? "") && text[look + 1] !== "$") {
          close = look;
          break;
        }
      }
    }
    if (close === -1) { plain += "$"; at += 1; continue; }
    flush();
    parts.push({ kind: "math", tex: text.slice(at + 1, close), display: false });
    at = close + 1;
  }
  flush();
  return parts;
}

const SI_UNITS: Record<string, string> = {
  kilo: "k", mega: "M", giga: "G", milli: "m", micro: "\\mu ", nano: "n", centi: "c",
  gram: "g", metre: "m", meter: "m", second: "s", ampere: "A", volt: "V", ohm: "\\Omega", watt: "W",
  joule: "J", newton: "N", hertz: "Hz", kelvin: "K", mole: "mol", litre: "L", liter: "L", pascal: "Pa",
  coulomb: "C", celsius: "^\\circ C", degreeCelsius: "^\\circ C", degree: "^\\circ", percent: "\\%",
};

function siUnit(unit: string): string {
  return unit
    .replace(/\\per\s*/g, "/")
    .replace(/\\squared/g, "^2")
    .replace(/\\cubed/g, "^3")
    .replace(/\\([a-zA-Z]+)/g, (whole, name: string) => SI_UNITS[name] ?? whole)
    .trim();
}

// Words with a Vietnamese letter (Latin with marks), and the plain words
// next to them in the same phrase: "thời gian", "quãng đường đi được".
const VIET_LETTER = "\\u00C0-\\u024F\\u1E00-\\u1EFF";
const WORD = `[A-Za-z${VIET_LETTER}]+`;
const PHRASE = `(?:${WORD}[ \\t]+)*[A-Za-z]*[${VIET_LETTER}][A-Za-z${VIET_LETTER}]*(?:[ \\t]+${WORD})*`;
// A command (kept, so "\cdot đường" does not swallow "cdot"), a group that is
// already text, or a Vietnamese phrase (wrapped in \text{}).
const IN_MATH = new RegExp(
  `(\\\\(?:text|textbf|textit|mathrm|mathbf|operatorname|mbox|ce|pu)\\s*\\{[^{}]*\\})|(\\\\[a-zA-Z]+)|(${PHRASE})`,
  "g",
);

/** One formula, made drawable by KaTeX (see the file comment). */
export function fixTex(tex: string): string {
  return tex
    .replace(/\\require\s*\{[^{}]*\}/g, "")
    .replace(/\\(begin|end)\{(align|eqnarray)\*?\}/g, "\\$1{aligned}")
    .replace(/\\(begin|end)\{gather\*?\}/g, "\\$1{gathered}")
    .replace(/\\(?:SI|qty)\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (_m, value: string, unit: string) => `${value}\\,\\mathrm{${siUnit(unit)}}`)
    .replace(/\\(?:si|unit)\s*\{([^{}]*)\}/g, (_m, unit: string) => `\\mathrm{${siUnit(unit)}}`)
    .replace(/\\num\s*\{([^{}]*)\}/g, "$1")
    .replace(IN_MATH, (whole, kept?: string, command?: string, phrase?: string) =>
      phrase ? `\\text{${phrase}}` : whole);
}

// "2*3*4", "a*b": a star between two letters / digits is a star, not italics.
const INNER_STAR = /(?<=[\p{L}\p{N}])\*(?=[\p{L}\p{N}])/gu;
// Code is left exactly as written.
const CODE = /(```[\s\S]*?```|`[^`\n]*`)/g;

/** Markdown with its formulas made drawable: what remark-math + KaTeX receive. */
export function prepareMarkdown(text: string): string {
  return normalizeDelimiters(text).split(CODE).map((piece, index) => {
    if (index % 2 === 1) return piece; // code
    return splitMath(piece).map((part) => part.kind === "math"
      ? (part.display ? `$$${fixTex(part.tex)}$$` : `$${fixTex(part.tex)}$`)
      : part.text.replace(/\$/g, "\\$").replace(INNER_STAR, "\\*")).join("");
  }).join("");
}

/** A page reading or a quiz line: plain text and formulas, no Markdown. */
export function mathParts(text: string): MathPart[] {
  return splitMath(normalizeDelimiters(text)).map((part) => part.kind === "math" ? { ...part, tex: fixTex(part.tex) } : part);
}
