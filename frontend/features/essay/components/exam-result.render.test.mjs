import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// Render the real result component. Stub only unrelated Markdown/file children
// so this focused test needs neither a browser nor an API server.
const require = createRequire(import.meta.url);
const source = readFileSync(new URL("./exam-result.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const module = { exports: {} };
function localRequire(name) {
  if (name === "lucide-react") return { CheckCircle2: () => null, ScanText: () => null };
  if (name.includes("markdown-content")) return { MarkdownContent: ({ children }) => React.createElement("div", null, children) };
  if (name === "./exam-files") return { ExamOriginals: () => null, fileRoles: {} };
  return require(name);
}
new Function("require", "module", "exports", compiled)(localRequire, module, module.exports);
const { ExamResult } = module.exports;

function result(kind = "written", points = "3") {
  const options = kind === "multiple_choice" ? { A: "Đúng", B: "Sai" } : {};
  return {
    id: "local", state: "needs_review", kind, ai_total: null, max_total: "10", files: [], official: null,
    analysis: {
      questions: [{ id: "1", prompt: "Câu hỏi", max_points: "5", options }, { id: "2", prompt: "Câu tiếp", max_points: "5", options }],
      grades: [{ id: "1", points, max_points: "5", feedback: "Nhận xét", correction: "Lời giải", source: "ai", criteria: [], correct_options: [] }],
      answers: [], pages: [], review_items: [{ id: "2", reason: "Chưa chấm đủ" }], reason: "",
    },
  };
}

test("partial written grading shows earned points instead of a wrong-answer label", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result() }));
  assert.match(html, /AI 3 \/ 5/);
  assert.match(html, /Đã chấm 1 \/ 2 câu/);
  assert.doesNotMatch(html, />Sai<|câu đúng/);
});

test("zero points in a written answer remain an explicit numeric score", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result("written", "0") }));
  assert.match(html, /AI 0 \/ 5/);
});

test("partial multiple-choice results retain their correct-answer summary", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result("multiple_choice", "5") }));
  assert.match(html, /1 \/ 1 câu đúng/);
  assert.match(html, />Đúng</);
});
