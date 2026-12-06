import assert from "node:assert/strict";
import { test } from "node:test";
import { fixTex, mathParts, prepareMarkdown, splitMath } from "./math-text";

const kinds = (text: string) => splitMath(text).map((part) => (part.kind === "math" ? `[${part.tex}]` : part.text)).join("");

test("a dollar sign that is not maths stays text (Pandoc's rule)", () => {
  // prices, variables of PHP / shell
  assert.equal(kinds("Giá vé là $5 và phí dịch vụ $10, tổng 15 USD."), "Giá vé là $5 và phí dịch vụ $10, tổng 15 USD.");
  assert.equal(kinds("Khoản $1,000 sau 2 năm thành $1,102.50."), "Khoản $1,000 sau 2 năm thành $1,102.50.");
  assert.equal(kinds("biến $x và $y cộng lại: echo $x + $y;"), "biến $x và $y cộng lại: echo $x + $y;");
  // real formulas still are
  assert.equal(kinds("Ta có $x^2 + 1 = 0$ vô nghiệm."), "Ta có [x^2 + 1 = 0] vô nghiệm.");
  assert.equal(kinds("$a$ và $b$"), "[a] và [b]");
  assert.equal(kinds("$$\\frac{1}{2}$$"), "[\\frac{1}{2}]");
  assert.equal(kinds("giá \\$5"), "giá $5");
});

test("a formula does not run across paragraphs", () => {
  assert.equal(kinds("Giá $5.\n\nCâu sau $x$"), "Giá $5.\n\nCâu sau [x]");
});

test("Vietnamese words inside a formula become \\text{}", () => {
  assert.equal(fixTex("v = \\frac{quãng đường}{thời gian}"), "v = \\frac{\\text{quãng đường}}{\\text{thời gian}}");
  assert.equal(fixTex("x \\cdot đường"), "x \\cdot \\text{đường}"); // the command is not swallowed
  assert.equal(fixTex("v = \\frac{\\text{quãng đường}}{t}"), "v = \\frac{\\text{quãng đường}}{t}"); // already text
  assert.equal(fixTex("\\ce{H2SO4} + \\Delta x"), "\\ce{H2SO4} + \\Delta x"); // nothing Vietnamese
});

test("commands KaTeX lacks are rewritten", () => {
  assert.equal(fixTex("\\begin{align} a &= b \\end{align}"), "\\begin{aligned} a &= b \\end{aligned}");
  assert.equal(fixTex("\\begin{align*} a \\end{align*}"), "\\begin{aligned} a \\end{aligned}");
  assert.equal(fixTex("\\require{cancel} \\cancel{x}"), " \\cancel{x}");
  assert.equal(fixTex("v = \\SI{20}{m/s}"), "v = 20\\,\\mathrm{m/s}");
  assert.equal(fixTex("\\qty{9.8}{\\metre\\per\\second\\squared}"), "9.8\\,\\mathrm{m/s^2}");
  assert.equal(fixTex("\\si{\\kilo\\gram}"), "\\mathrm{kg}");
  assert.equal(fixTex("\\num{1500}"), "1500");
});

test("Markdown gets escaped dollars, stars between digits and its code untouched", () => {
  assert.equal(prepareMarkdown("Giá $5 và $10"), "Giá \\$5 và \\$10");
  assert.equal(prepareMarkdown("phép 2*3*4 và **đậm**"), "phép 2\\*3\\*4 và **đậm**");
  assert.equal(prepareMarkdown("Lệnh `echo $HOME` và ```\nx = 2*3\n```"), "Lệnh `echo $HOME` và ```\nx = 2*3\n```");
  assert.equal(prepareMarkdown("Ta có \\(x^2\\) và \\[y = 1\\]"), "Ta có $x^2$ và $$y = 1$$");
  assert.equal(prepareMarkdown("$v = \\frac{quãng đường}{t}$"), "$v = \\frac{\\text{quãng đường}}{t}$");
});

test("a page reading is text and formulas, line breaks kept", () => {
  const parts = mathParts("Câu 18. Số oxi hóa của S trong $\\ce{H2SO4}$ là\nA. +4.   B. +6.");
  assert.deepEqual(parts.map((p) => p.kind), ["text", "math", "text"]);
  assert.equal(parts[2].kind === "text" && parts[2].text, " là\nA. +4.   B. +6.");
});
