import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// Render the real confirmation panel; stub only the button, icons, API and
// the original-file viewer (which fetches the photo).
const require = createRequire(import.meta.url);
const source = readFileSync(new URL("./exam-confirm.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const loaded = { exports: {} };
function localRequire(name) {
  if (name === "lucide-react") return { CheckCheck: () => null, Wand2: () => null };
  if (name.includes("components/ui/button")) return { Button: ({ children, disabled }) => React.createElement("button", { disabled }, children) };
  if (name === "../services/exam-api") return { examApi: {} };
  if (name === "./exam-files") {
    return {
      OriginalFile: ({ file }) => React.createElement("img", { alt: file.name }),
      fileRoles: { exam: "Đề thi", answer: "Bài làm", official: "Đáp án chính thức" },
    };
  }
  return require(name);
}
new Function("require", "module", "exports", compiled)(localRequire, loaded, loaded.exports);
const { ConfirmReadings, pagesToConfirm } = loaded.exports;

const page = (extra) => ({ role: "answer", file: "bai.jpg", page: 1, text: "Câu 3: s = 37,5 m", readable: true, choices: [], ...extra });

function submission(pages) {
  return {
    id: "s1", revision: 2, state: "awaiting_review", kind: null, ai_total: null, max_total: null, created_at: "",
    title: "", files: [{ id: "f1", role: "answer", name: "bai.jpg", media_type: "image/jpeg" }],
    analysis: { reason: "", questions: [], answers: [], grades: [], pages },
  };
}
const render = (props) => renderToStaticMarkup(React.createElement(ConfirmReadings, { onUpdated() {}, ...props }));

test("review and edit show every page; unsure only unread pages not yet confirmed", () => {
  const clear = page({ file: "ro.jpg" });
  const unread = page({ file: "mo.jpg", readable: false, text: "" });
  const done = page({ file: "xong.jpg", readable: false, confirmed: true });
  assert.deepEqual(pagesToConfirm([clear, unread, done], "unsure").map((p) => p.file), ["mo.jpg"]);
  assert.equal(pagesToConfirm([clear, unread, done], "review").length, 3);
  assert.equal(pagesToConfirm([clear, done], "edit").length, 2);
});

test("before grading, each page shows the photo, the editable reading and 'Nhờ AI sửa'", () => {
  const html = render({ submission: submission([page({ reading_note: "Mép phải bị mờ." })]), mode: "review" });
  assert.match(html, /Xem bản đọc trước khi chấm/);
  assert.match(html, /alt="bai.jpg"/);
  assert.match(html, /<textarea[^>]*>Câu 3: s = 37,5 m<\/textarea>/);
  assert.match(html, /AI ghi chú: Mép phải bị mờ\./);
  assert.match(html, /Nhờ AI sửa/);
  assert.match(html, /placeholder="Ví dụ: câu 3 tôi viết 37,5 chứ không phải 375"/);
  // nothing asked yet: the AI button waits for a request
  assert.match(html, /<button disabled=""> AI sửa<\/button>/);
  assert.match(html, /<button> Xác nhận và chấm<\/button>/);
});

test("an unread page with no text cannot be confirmed until it is written in", () => {
  const html = render({ submission: submission([page({ readable: false, text: "" })]), mode: "review" });
  assert.match(html, /Chưa đọc rõ/);
  assert.match(html, /<button disabled=""> Xác nhận và chấm<\/button>/);
});

test("the unsure panel shows nothing when every page was read", () => {
  assert.equal(render({ submission: submission([page()]), mode: "unsure" }), "");
});
