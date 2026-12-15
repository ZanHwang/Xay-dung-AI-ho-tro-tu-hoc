import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// Render the real confirmation card and full-screen check (exam-confirm.tsx,
// reading-check.tsx); stub only the button, icons, panels, hooks, API and the
// PDF viewer.
const require = createRequire(import.meta.url);
const div = ({ children }) => React.createElement("div", null, children);
const stubs = {
  "lucide-react": new Proxy({}, { get: () => () => null }),
  "@/components/ui/button": { Button: ({ children, disabled }) => React.createElement("button", { disabled }, children) },
  "@/components/ui/resizable": { ResizablePanelGroup: div, ResizablePanel: div, ResizableHandle: () => null },
  "@/hooks/use-mobile": { useIsMobile: () => false },
  "@/hooks/use-modal-layer": { useModalLayer: () => () => {} },
  "@/features/reading/components/pdf-viewer": { PdfViewer: () => React.createElement("canvas") },
  "../services/exam-api": { examApi: {} },
  "@/features/tutor/components/math-text": { MathText: ({ children }) => React.createElement("div", { className: "math" }, children) },
};

function load(file) {
  const source = readFileSync(new URL(file, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const loaded = { exports: {} };
  const localRequire = (name) => stubs[name] ?? (name === "./reading-check" ? check : require(name));
  new Function("require", "module", "exports", compiled)(localRequire, loaded, loaded.exports);
  return loaded.exports;
}
const check = load("./reading-check.tsx");
const { ConfirmReadings, pagesToConfirm } = load("./exam-confirm.tsx");
const { groupByImage } = check;

const page = (extra) => ({ role: "answer", file: "bai.jpg", page: 1, text: "Câu 3: s = 37,5 m", readable: true, choices: [], ...extra });
const files = [
  { id: "f1", role: "answer", name: "bai.jpg", media_type: "image/jpeg" },
  { id: "f2", role: "combined", name: "de-va-bai.jpg", media_type: "image/jpeg" },
  { id: "f3", role: "exam", name: "de.pdf", media_type: "application/pdf" },
];

function submission(pages) {
  return {
    id: "s1", revision: 2, state: "awaiting_review", kind: null, ai_total: null, max_total: null, created_at: "",
    title: "", files, analysis: { reason: "", questions: [], answers: [], grades: [], pages },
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

test("a 'Làm trên đề' photo read twice is one image with the handwriting first", () => {
  const groups = groupByImage([
    page({ role: "exam", file: "de-va-bai.jpg", text: "Câu 1. Tính gia tốc" }),
    page({ role: "answer", file: "de-va-bai.jpg", text: "a = 2 m/s²" }),
    page({ role: "exam", file: "de.pdf", page: 1 }),
    page({ role: "exam", file: "de.pdf", page: 2 }),
    page({ role: "answer", file: "bai.jpg" }),
  ], files);
  assert.deepEqual(groups.map((g) => [g.name, g.page, g.readings.map((r) => r.role)]), [
    ["de-va-bai.jpg", 1, ["answer", "exam"]],
    ["de.pdf", 1, ["exam"]],
    ["de.pdf", 2, ["exam"]],
    ["bai.jpg", 1, ["answer"]],
  ]);
  assert.equal(groups[0].file.id, "f2");
});

test("same file name as exam and as answer upload stays two images", () => {
  const sameName = [
    { id: "e", role: "exam", name: "anh.jpg", media_type: "image/jpeg" },
    { id: "a", role: "answer", name: "anh.jpg", media_type: "image/jpeg" },
  ];
  const groups = groupByImage([page({ role: "exam", file: "anh.jpg" }), page({ role: "answer", file: "anh.jpg" })], sameName);
  assert.equal(groups.length, 2);
});

test("before grading the check opens full screen: one photo, tabs Bài làm / Đề, circled answers and 'Nhờ AI sửa'", () => {
  const html = render({
    submission: submission([
      page({ role: "exam", file: "de-va-bai.jpg", text: "Câu 18. Tính gia tốc" }),
      page({ role: "answer", file: "de-va-bai.jpg", text: "", reading_note: "Mép phải bị mờ.",
        choices: [{ label: "18", selected_options: ["B"] }, { label: "19", selected_options: [] }] }),
      page({ file: "bai.jpg" }),
    ]),
    mode: "review", bare: true,
  });
  assert.match(html, /role="dialog"/);
  assert.match(html, /Ảnh 1\/2 · đã xem 1\/2/);
  assert.match(html, /role="tab" aria-selected="true"[^>]*>Bài làm/);
  assert.match(html, /role="tab" aria-selected="false"[^>]*>Đề/);
  // the circled answers as a table: question number as printed, B pressed, 19 blank
  assert.match(html, /aria-label="Số câu của dòng 1" value="18"/);
  assert.match(html, /aria-pressed="true" aria-label="Câu 18: B"/);
  assert.match(html, /aria-pressed="false" aria-label="Câu 18: A"/);
  assert.match(html, /bỏ trống/);
  assert.match(html, /Thêm câu/);
  assert.match(html, /Phần viết tay \(nếu có\)/);
  assert.match(html, /AI ghi chú: Mép phải bị mờ\./);
  assert.match(html, /placeholder="Ví dụ: câu 3 tôi viết 37,5 chứ không phải 375"/);
  assert.match(html, /aria-label="Ảnh 2, chưa xem"/);
  // circles only, no handwriting: it can be graded
  assert.match(html, /<button> Xác nhận và chấm<\/button>/);
  assert.match(html, /Đang tải ảnh gốc…/);
});

test("questions in doubt are listed with their reason and block grading until looked at", () => {
  const html = render({
    submission: submission([
      page({ choices: [{ label: "7", selected_options: ["B"] }], doubts: [{ label: "7", reason: "lượt đọc thứ hai thấy A, không phải B" }] }),
    ]),
    mode: "review", bare: true,
  });
  assert.match(html, /1 câu cần xem kỹ/);
  assert.match(html, /Câu 7<\/b>: lượt đọc thứ hai thấy A, không phải B/);
  assert.match(html, /còn 1 câu cần xem kỹ/);
  assert.match(html, /aria-label="Ảnh 1, cần xem"/);
  assert.match(html, /<button disabled=""> Xác nhận và chấm<\/button>/);
});

test("a reading with text shows its formulas drawn, 'Sửa' for the raw text", () => {
  const html = render({ submission: submission([page({ role: "exam", file: "de.pdf", text: "Câu 1. $x^2 = 4$" })]), mode: "review", bare: true });
  assert.match(html, /<div class="math">Câu 1\. \$x\^2 = 4\$<\/div>/);
  assert.match(html, /Sửa/);
  assert.doesNotMatch(html, /<textarea[^>]*aria-label="Bản AI đọc phần đề"/);
});

test("an unread page with no text and no circles cannot be confirmed until it is written in", () => {
  const html = render({ submission: submission([page({ readable: false, text: "" })]), mode: "review", bare: true });
  assert.match(html, /Chưa đọc rõ/);
  assert.match(html, /aria-label="Ảnh 1, cần xem"/);
  assert.match(html, /Hãy thêm đáp án khoanh hoặc chép phần viết tay\./);
  assert.match(html, /<button disabled=""> Xác nhận và chấm<\/button>/);
});

test("the unsure card waits for a click before opening, and shows nothing when every page was read", () => {
  const html = render({ submission: submission([page({ readable: false, text: "" })]), mode: "unsure" });
  assert.match(html, /Mở để kiểm tra/);
  assert.match(html, /1 ảnh cần xem/);
  assert.doesNotMatch(html, /role="dialog"/);
  assert.doesNotMatch(html, /Xác nhận và chấm<\/button>/); // only inside the check
  assert.equal(render({ submission: submission([page()]), mode: "unsure" }), "");
});
