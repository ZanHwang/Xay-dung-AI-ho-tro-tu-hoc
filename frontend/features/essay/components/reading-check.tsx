"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle, Check, CheckCheck, ChevronLeft, ChevronRight, Eye, Maximize2, PencilLine, Plus, ScanText, X, ZoomIn, ZoomOut,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { useIsMobile } from "@/hooks/use-mobile";
import { useModalLayer } from "@/hooks/use-modal-layer";
import { PdfViewer } from "@/features/reading/components/pdf-viewer";
import { MathText } from "@/features/tutor/components/math-text";
import { examApi, type CircledAnswer, type ExamFile, type PageReading, type ReadingDoubt, type Submission } from "../services/exam-api";

/** One photo (or one page of a PDF) and every reading the AI made of it: a
 * "Làm trên đề" photo is read twice - its printed questions (exam) and the
 * learner's handwriting (answer) - but is checked once, with a tab for each. */
export interface ImageGroup {
  key: string;
  file: ExamFile | undefined;
  name: string;
  page: number;
  readings: PageReading[];
}

export const readingKey = (page: PageReading) => `${page.role}|${page.file}|${page.page}`;
export const doubtKey = (page: PageReading, doubt: ReadingDoubt) => `${readingKey(page)}|${doubt.label}`;

const ROLE_ORDER: Record<string, number> = { answer: 0, exam: 1, official: 2 };
export const readingLabel: Record<string, string> = { answer: "Bài làm", exam: "Đề", official: "Đáp án" };

/** The file a reading came from: its own role's upload, or the "combined" photo it was read from. */
export function fileOf(page: PageReading, files: ExamFile[]): ExamFile | undefined {
  return files.find((item) => item.role === page.role && item.name === page.file)
    ?? files.find((item) => item.role === "combined" && item.name === page.file);
}

/** Readings grouped by the image they were read from, in upload order; the
 * handwriting first inside a group (it is the one most often misread). */
export function groupByImage(pages: PageReading[], files: ExamFile[]): ImageGroup[] {
  const groups: ImageGroup[] = [];
  const byKey = new Map<string, ImageGroup>();
  for (const page of pages) {
    const file = fileOf(page, files);
    const key = `${file ? file.id : `${page.role}:${page.file}`}|${page.page}`;
    let group = byKey.get(key);
    if (!group) {
      group = { key, file, name: page.file, page: page.page, readings: [] };
      byKey.set(key, group);
      groups.push(group);
    }
    group.readings.push(page);
  }
  for (const group of groups) {
    group.readings.sort((a, b) => (ROLE_ORDER[a.role] ?? 9) - (ROLE_ORDER[b.role] ?? 9));
  }
  return groups;
}

const ZOOMS = [0.5, 0.75, 1, 1.5, 2, 3];

/** The photo, fitted to the panel; zoom in and drag (or scroll) to move around. */
function ZoomableImage({ url, alt }: { url: string; alt: string }) {
  const [zoom, setZoom] = useState(1);
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const step = (direction: 1 | -1) => setZoom((current) => {
    const index = ZOOMS.indexOf(current) + direction;
    return ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, index))];
  });
  return (
    <div className="check-image">
      <div className="check-tools" role="toolbar" aria-label="Phóng to ảnh">
        <Button type="button" variant="outline" size="sm" aria-label="Thu nhỏ" disabled={zoom === ZOOMS[0]} onClick={() => step(-1)}><ZoomOut aria-hidden /></Button>
        <span className="meta" aria-live="polite">{Math.round(zoom * 100)}%</span>
        <Button type="button" variant="outline" size="sm" aria-label="Phóng to" disabled={zoom === ZOOMS[ZOOMS.length - 1]} onClick={() => step(1)}><ZoomIn aria-hidden /></Button>
        <Button type="button" variant="outline" size="sm" aria-label="Vừa khung" disabled={zoom === 1} onClick={() => setZoom(1)}><Maximize2 aria-hidden /></Button>
      </div>
      <div
        ref={box}
        className="check-image-box"
        style={{ cursor: zoom > 1 ? "grab" : undefined }}
        onPointerDown={(event) => {
          if (zoom <= 1 || !box.current) return;
          drag.current = { x: event.clientX, y: event.clientY, left: box.current.scrollLeft, top: box.current.scrollTop };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          if (!drag.current || !box.current) return;
          box.current.scrollLeft = drag.current.left - (event.clientX - drag.current.x);
          box.current.scrollTop = drag.current.top - (event.clientY - drag.current.y);
        }}
        onPointerUp={() => { drag.current = null; }}
        onPointerCancel={() => { drag.current = null; }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url} alt={alt} draggable={false}
          style={zoom === 1 ? { maxWidth: "100%", maxHeight: "100%" } : { width: `${zoom * 100}%`, maxWidth: "none" }}
        />
      </div>
    </div>
  );
}

/** Left side: the original photo, or the page of a PDF in the reading view's PDF viewer. */
function OriginalImage({ submissionId, group }: { submissionId: string; group: ImageGroup }) {
  const [state, setState] = useState<{ url: string; pdf: ArrayBuffer | null; error: string }>({ url: "", pdf: null, error: "" });
  const [pdfPage, setPdfPage] = useState(group.page);
  const file = group.file;
  useEffect(() => {
    if (!file) return;
    let current = true;
    let objectUrl = "";
    examApi.file(submissionId, file.id).then(async (blob) => {
      if (!current) return;
      if (file.media_type === "application/pdf") {
        const pdf = await blob.arrayBuffer();
        if (current) setState({ url: "", pdf, error: "" });
      } else {
        objectUrl = URL.createObjectURL(blob);
        setState({ url: objectUrl, pdf: null, error: "" });
      }
    }).catch((err: unknown) => {
      if (current) setState({ url: "", pdf: null, error: err instanceof Error ? err.message : "Chưa tải được ảnh gốc." });
    });
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [submissionId, file]);

  if (!file) return <p className="meta check-empty">Không tìm thấy tệp gốc.</p>;
  if (state.error) return <p role="alert" className="error-box m-4">{state.error}</p>;
  if (state.pdf) return <PdfViewer data={state.pdf} currentPage={pdfPage} onPageChange={setPdfPage} />;
  if (!state.url) return <p role="status" className="meta check-empty">Đang tải ảnh gốc…</p>;
  return <ZoomableImage url={state.url} alt={group.name} />;
}

const LETTERS = ["A", "B", "C", "D"];

/** The circled answers of an answer page, to check against the photo: the
 * question number (as printed), the options marked, remove, add (plan S2). */
function CircledTable({ rows, disabled, onChange }: {
  rows: CircledAnswer[]; disabled: boolean; onChange: (rows: CircledAnswer[]) => void;
}) {
  const letters = [...new Set([...LETTERS, ...rows.flatMap((row) => row.selected_options)])].sort();
  const set = (at: number, next: CircledAnswer) => onChange(rows.map((row, index) => (index === at ? next : row)));
  function add() {
    const last = Number(rows.at(-1)?.label);
    onChange([...rows, { label: Number.isFinite(last) && rows.length ? String(last + 1) : "", selected_options: [] }]);
  }
  return (
    <div className="space-y-1">
      <b className="block">Đáp án khoanh AI đọc được <span className="meta font-normal">— bấm để sửa</span></b>
      <div className="circled" role="group" aria-label="Đáp án khoanh">
        {rows.length ? null : <p className="meta px-3 py-2">AI không thấy đáp án khoanh nào trên ảnh này.</p>}
        {rows.map((row, at) => (
          <div key={at} className="circled-row">
            <span className="meta">Câu</span>
            <input
              className="input circled-num" value={row.label} disabled={disabled} maxLength={48} inputMode="numeric"
              aria-label={`Số câu của dòng ${at + 1}`}
              onChange={(event) => set(at, { ...row, label: event.currentTarget.value })}
            />
            {letters.map((letter) => {
              const on = row.selected_options.includes(letter);
              return (
                <button
                  key={letter} type="button" className={`circled-opt${on ? " is-on" : ""}`} disabled={disabled}
                  aria-pressed={on} aria-label={`Câu ${row.label || at + 1}: ${letter}`}
                  onClick={() => set(at, { ...row, selected_options: on ? row.selected_options.filter((item) => item !== letter) : [letter] })}
                >
                  {letter}
                </button>
              );
            })}
            {row.selected_options.length ? null : <span className="pill pill-amber">bỏ trống</span>}
            <button
              type="button" className="circled-del" disabled={disabled} aria-label={`Xóa câu ${row.label || at + 1}`}
              onClick={() => onChange(rows.filter((_, index) => index !== at))}
            >
              <X className="size-4" aria-hidden />
            </button>
          </div>
        ))}
        <div className="circled-add">
          <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={add}>
            <Plus aria-hidden /> Thêm câu
          </Button>
        </div>
      </div>
    </div>
  );
}

/** A reading shown with its formulas drawn; "Sửa" opens the raw text (plan S4). */
function ReadingText({ label, text, limit, disabled, editing, onEditing, onText, placeholder }: {
  label: string; text: string; limit: number; disabled: boolean; editing: boolean;
  onEditing: (editing: boolean) => void; onText: (text: string) => void; placeholder?: string;
}) {
  const raw = editing || !text.trim();
  return (
    <div className="check-text">
      <div className="flex items-center gap-2">
        <b className="grow">{label}</b>
        {text.trim() ? (
          <Button type="button" variant="outline" size="sm" onClick={() => onEditing(!editing)}>
            {editing ? <><Eye aria-hidden /> Xem</> : <><PencilLine aria-hidden /> Sửa</>}
          </Button>
        ) : null}
      </div>
      {raw ? (
        <textarea
          className="input w-full font-mono text-sm" value={text} maxLength={limit} disabled={disabled}
          aria-label={label} placeholder={placeholder}
          onChange={(event) => onText(event.currentTarget.value)}
        />
      ) : (
        <MathText className="check-preview">{text}</MathText>
      )}
    </div>
  );
}

/** The questions the learner has to compare with the photo before grading (plan V). */
function DoubtList({ page, looked, disabled, onLooked }: {
  page: PageReading; looked: Set<string>; disabled: boolean; onLooked: (key: string, done: boolean) => void;
}) {
  const doubts = page.doubts ?? [];
  if (!doubts.length) return null;
  return (
    <div className="doubts" role="group" aria-label="Câu cần xem kỹ">
      <b className="block"><AlertTriangle className="mr-1 inline size-4" aria-hidden />{doubts.length} câu cần xem kỹ</b>
      <p className="meta">So với ảnh, sửa bên dưới nếu sai, rồi đánh dấu đã xem.</p>
      {doubts.map((doubt) => {
        const key = doubtKey(page, doubt);
        return (
          <label key={key} className="doubt">
            <input
              type="checkbox" checked={looked.has(key)} disabled={disabled}
              onChange={(event) => onLooked(key, event.currentTarget.checked)}
            />
            <span><b>{/^\d|^[A-Z]+\.\d/.test(doubt.label) ? `Câu ${doubt.label}` : "Phần không có số câu"}</b>: {doubt.reason}</span>
          </label>
        );
      })}
    </div>
  );
}

/** A reading has something to grade: text, or (answer pages) circled answers. */
export function hasContent(page: PageReading, text: string, marks: CircledAnswer[] | undefined): boolean {
  return Boolean(text.trim()) || (page.role === "answer" && (marks ?? []).some((mark) => mark.selected_options.length));
}

export function ReadingCheck({
  submission, groups, title, note, texts, onText, choices, onChoices, looked, onLooked, textLimit, fixer, busy, error, canConfirm, onConfirm, onClose,
}: {
  submission: Submission;
  groups: ImageGroup[];
  textLimit: number;
  title: string;
  note: string;
  texts: Record<string, string>;
  onText: (key: string, value: string) => void;
  /** The circled answers of each answer reading, as checked so far. */
  choices: Record<string, CircledAnswer[]>;
  onChoices: (key: string, rows: CircledAnswer[]) => void;
  /** Questions in doubt already compared with the photo (doubtKey). */
  looked: Set<string>;
  onLooked: (key: string, done: boolean) => void;
  /** "Nhờ AI sửa" for one reading (kept in exam-confirm.tsx). */
  fixer: (text: string, onFixed: (text: string) => void) => React.ReactNode;
  busy: boolean;
  error: string;
  canConfirm: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const [index, setIndex] = useState(0);
  const [seen, setSeen] = useState<Set<string>>(() => new Set(groups[0] ? [groups[0].key] : []));
  const [tabs, setTabs] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const narrow = useIsMobile();
  const layerRef = useModalLayer(onClose);
  const group = groups[Math.min(index, groups.length - 1)];
  if (!group) return null;
  const role = tabs[group.key] ?? group.readings[0].role;
  const reading = group.readings.find((item) => item.role === role) ?? group.readings[0];
  const key = readingKey(reading);
  const text = texts[key] ?? "";
  const filled = (page: PageReading) => hasContent(page, texts[readingKey(page)] ?? "", choices[readingKey(page)]);
  // the AI was unsure, or nothing is left to grade on it
  const flagged = (page: PageReading) => !filled(page) || (!page.readable && !(page.role === "answer" && filled(page)));
  const waiting = (page: PageReading) => (page.doubts ?? []).filter((doubt) => !looked.has(doubtKey(page, doubt))).length;
  const needsLook = (item: ImageGroup) => item.readings.some((page) => flagged(page) || waiting(page) > 0);
  const left = groups.reduce((sum, item) => sum + item.readings.reduce((count, page) => count + waiting(page), 0), 0);

  /** The next reading with a question still to look at. */
  function goToDoubt() {
    const at = groups.findIndex((item) => item.readings.some((page) => waiting(page) > 0));
    const page = groups[at]?.readings.find((item) => waiting(item) > 0);
    if (!page) return;
    setTabs((previous) => ({ ...previous, [groups[at].key]: page.role }));
    go(at);
  }

  function go(next: number) {
    const target = groups[next];
    if (!target) return;
    setIndex(next);
    setSeen((previous) => new Set(previous).add(target.key));
  }

  return (
    <div className="overlay" ref={layerRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}>
      <div className="overlay-bar">
        {narrow ? null : <span className="file-ic" aria-hidden="true"><ScanText className="size-5" /></span>}
        <div>
          <h2>{title}</h2>
          <p role="status">Ảnh {index + 1}/{groups.length} · đã xem {seen.size}/{groups.length}{left ? ` · còn ${left} câu cần xem kỹ` : ""}</p>
        </div>
        {left ? <Button type="button" variant="outline" onClick={goToDoubt}>{narrow ? "Câu cần xem" : "Đến câu cần xem"}</Button> : null}
        {/* a phone keeps room for the status line: the same button, a shorter label */}
        <Button type="button" disabled={busy || !canConfirm || left > 0} onClick={onConfirm} aria-label={narrow ? "Xác nhận và chấm" : undefined}>
          <CheckCheck aria-hidden /> {busy ? "Đang gửi…" : narrow ? "Chấm" : "Xác nhận và chấm"}
        </Button>
        <button type="button" className="more" onClick={onClose} aria-label="Đóng (Esc), giữ chỗ đã sửa">
          <X className="size-5" />
        </button>
      </div>

      <ResizablePanelGroup orientation={narrow ? "vertical" : "horizontal"} className="min-h-0 flex-1">
        <ResizablePanel defaultSize={narrow ? 45 : 58} minSize={25}>
          <OriginalImage key={group.key} submissionId={submission.id} group={group} />
        </ResizablePanel>
        <ResizableHandle withHandle />
        <ResizablePanel defaultSize={narrow ? 55 : 42} minSize={25}>
          <div className="check-side">
            <p className="meta break-all">{group.name}{group.file?.media_type === "application/pdf" ? ` · Trang ${group.page}` : ""}</p>
            <p className="meta">{note}</p>
            {group.readings.length > 1 ? (
              <div role="tablist" aria-label="Bản đọc của ảnh này" className="segmented">
                {group.readings.map((item) => (
                  <button
                    key={item.role} type="button" role="tab"
                    aria-selected={item.role === reading.role} data-state={item.role === reading.role ? "active" : "inactive"}
                    onClick={() => setTabs((previous) => ({ ...previous, [group.key]: item.role }))}
                  >
                    {readingLabel[item.role] ?? item.role}
                    {flagged(item) || waiting(item) ? <AlertTriangle className="ml-1 inline size-4" aria-label="cần xem" /> : null}
                  </button>
                ))}
              </div>
            ) : null}
            {reading.readable || (filled(reading) && reading.role === "answer") ? null : <span className="pill pill-amber self-start">Chưa đọc rõ</span>}
            {reading.reading_note ? <p className="meta">AI ghi chú: {reading.reading_note}</p> : null}
            <DoubtList page={reading} looked={looked} disabled={busy} onLooked={onLooked} />
            {reading.role === "answer" ? (
              <CircledTable rows={choices[key] ?? []} disabled={busy} onChange={(rows) => onChoices(key, rows)} />
            ) : null}
            <ReadingText
              key={key}
              label={reading.role === "answer" ? "Phần viết tay (nếu có)" : `Bản AI đọc phần ${(readingLabel[reading.role] ?? "").toLowerCase()}`}
              text={text} limit={textLimit} disabled={busy}
              editing={editing[key] ?? false} onEditing={(on) => setEditing((previous) => ({ ...previous, [key]: on }))}
              onText={(value) => onText(key, value)}
              placeholder={reading.role === "answer" ? "Không có chữ viết tay trên ảnh này." : "Hãy chép lại nội dung phần này."}
            />
            {!filled(reading) ? (
              <p className="meta">{reading.role === "answer" ? "Hãy thêm đáp án khoanh hoặc chép phần viết tay." : "Hãy chép lại nội dung phần này."}</p>
            ) : null}
            {fixer(text, (fixed) => { onText(key, fixed); setEditing((previous) => ({ ...previous, [key]: true })); })}
            {error ? <p role="alert" className="error-box">{error}</p> : null}
          </div>
        </ResizablePanel>
      </ResizablePanelGroup>

      <div className="overlay-foot check-foot">
        <Button type="button" variant="outline" disabled={index === 0} onClick={() => go(index - 1)}>
          <ChevronLeft aria-hidden /> Ảnh trước
        </Button>
        <div className="check-strip" role="group" aria-label="Chọn ảnh">
          {groups.map((item, at) => {
            const flag = needsLook(item);
            const state = flag ? "cần xem" : seen.has(item.key) ? "đã xem" : "chưa xem";
            return (
              <button
                key={item.key} type="button" aria-current={at === index ? "true" : undefined}
                aria-label={`Ảnh ${at + 1}, ${state}`}
                className={`check-dot${at === index ? " is-current" : ""}${seen.has(item.key) ? " is-seen" : ""}${flag ? " is-flag" : ""}`}
                onClick={() => go(at)}
              >
                {flag ? <AlertTriangle className="size-3.5" aria-hidden /> : seen.has(item.key) ? <Check className="size-3.5" aria-hidden /> : null}
                {at + 1}
              </button>
            );
          })}
        </div>
        <Button type="button" variant="outline" disabled={index >= groups.length - 1} onClick={() => go(index + 1)}>
          Ảnh sau <ChevronRight aria-hidden />
        </Button>
      </div>
    </div>
  );
}
