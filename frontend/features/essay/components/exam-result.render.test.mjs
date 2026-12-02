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
const loaded = { exports: {} };
function localRequire(name) {
  if (name === "lucide-react") return { ScanText: () => null };
  if (name.includes("markdown-content")) return { MarkdownContent: ({ children }) => React.createElement("div", null, children) };
  if (name === "./exam-files") return { ExamOriginals: () => null, fileRoles: {} };
  return require(name);
}
new Function("require", "module", "exports", compiled)(localRequire, loaded, loaded.exports);
const { ExamResult } = loaded.exports;

function result(kind = "written", points = "3") {
  const options = kind === "multiple_choice" ? { A: "Đúng", B: "Sai" } : {};
  return {
    id: "local", state: "needs_review", kind, ai_total: null, max_total: "10", files: [],
    analysis: {
      questions: [{ id: "1", prompt: "Câu hỏi", max_points: "5", options }, { id: "2", prompt: "Câu tiếp", max_points: "5", options }],
      grades: [{ id: "1", points, max_points: "5", feedback: "Nhận xét", correction: "Lời giải", source: "ai", criteria: [], correct_options: [] }],
      answers: [], pages: [], review_items: [{ id: "2", reason: "Chưa chấm đủ" }], reason: "",
    },
  };
}

test("a partly right written answer says so, with no score", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result() }));
  assert.match(html, />Đúng một phần</);
  assert.match(html, />0\/2</);  // no question fully right out of two
  assert.match(html, /1 câu đúng một phần/);
  assert.match(html, /1 câu cần bạn kiểm tra/);
  assert.doesNotMatch(html, /điểm|AI 3/);
});

test("a written answer with nothing right is wrong, not a number", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result("written", "0") }));
  assert.match(html, />Sai</);
  assert.doesNotMatch(html, /AI 0|điểm/);
});

test("a right multiple-choice answer counts as a right question", () => {
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: result("multiple_choice", "5") }));
  assert.match(html, />1\/2</);
  assert.match(html, />câu đúng</);
  assert.match(html, />Đúng</);
});

test("each conclusion says how sure the AI is and why", () => {
  const sure = result("multiple_choice", "5");
  sure.analysis.grades[0] = { ...sure.analysis.grades[0], confidence: "high", confidence_notes: ["Đã tính lại bằng SymPy, khớp đáp án."] };
  const html = renderToStaticMarkup(React.createElement(ExamResult, { result: sure }));
  assert.match(html, />AI chắc chắn</);
  assert.match(html, /Đã tính lại bằng SymPy, khớp đáp án\./);
  const unsure = result();
  unsure.analysis.grades[0] = { ...unsure.analysis.grades[0], confidence: "low", confidence_notes: ["Bản đọc chưa được bạn xác nhận."] };
  assert.match(renderToStaticMarkup(React.createElement(ExamResult, { result: unsure })), />Nên xem lại</);
});
