import { ApiError, httpClient } from "@/services/http-client";
import { shrinkImage } from "./shrink-image";

export type Points = number | string;
export type ExamKind = "multiple_choice" | "written" | "mixed";
export type FileRole = "exam" | "answer" | "official";
/** "combined": the printed questions and the work on the same sheet. */
export type UploadRole = FileRole | "combined";

export interface Question {
  id: string;
  prompt: string;
  max_points: Points;
  options: Record<string, string>;
}

export interface Criterion {
  label: string;
  max_points: Points;
}

export interface RecognizedAnswer {
  id: string;
  status: "answered" | "blank" | "unreadable";
  text: string;
  selected_options: string[];
  evidence: string;
}

export interface ExamFile {
  id: string;
  role: UploadRole;
  name: string;
  media_type: string;
}

export interface QuestionGrade {
  id: string;
  points: Points;
  max_points: Points;
  correct_options: string[];
  feedback: string;
  correction: string;
  source: "official" | "ai";
  criteria: (Criterion & { points: Points; quote: string; feedback: string })[];
  /** high: the key was checked and the learner confirmed the readings. */
  confidence?: "high" | "low" | null;
  confidence_notes?: string[];
}

export interface SubmissionSummary {
  id: string;
  title: string;
  // grading: the AI is still reading and grading it (ask again later);
  // awaiting_review: read, waiting for the learner to check the readings;
  // failed: grading could not finish - analysis.reason says why.
  state: "grading" | "awaiting_review" | "graded" | "needs_review" | "failed";
  kind: ExamKind | null;
  ai_total: Points | null;
  max_total: Points | null;
  created_at: string;
  /** Shown instead of a score: questions fully right out of all (null until graded). */
  correct_count?: number | null;
  question_count?: number | null;
}

export interface Submission extends SubmissionSummary {
  revision: number;
  analysis: {
    reason: string;
    questions: Question[];
    answers: RecognizedAnswer[];
    grades: QuestionGrade[];
    review_items?: { id: string; reason: string }[];
    pages: PageReading[];
  };
  files: ExamFile[];
}

export interface ReadingDoubt { label: string; reason: string }

export interface PageReading {
  role: FileRole; file: string; page: number; text: string; readable: boolean;
  /** What the AI says it could not read well on this page. */
  reading_note?: string;
  choices: CircledAnswer[];
  /** Questions to look at before grading: two readings differ, a crossed-out circle, the AI unsure. */
  doubts?: ReadingDoubt[];
  /** The learner already checked / corrected this reading. */
  confirmed?: boolean;
}

/** What the learner did with a missed question: answered it right, understood the solution (written), or left it out. */
export type MistakeDone = "right" | "understood" | "skipped";

/** A missed question with all that is needed to do it again. */
export interface QuestionToRedo {
  id: string; question_id: string; submission_id: string; handed_in_at: string;
  prompt: string; options: Record<string, string>;
  /** More than one option is right. */
  several: boolean;
  right: string[]; solution: string; feedback: string;
  /** The AI is not sure of the right answer. */
  unsure: boolean;
  /** What was answered in the paper. */
  blank: boolean; picked: string[]; answer: string;
}

/** "Câu cần làm lại": the topic to work on first on top. */
export interface QuestionsToRedo {
  left: number;
  fixed: number;
  topics: { topic: string; questions: QuestionToRedo[] }[];
}

/** P1: a mistake of one paper and how many times its topic went wrong in all papers. */
export interface PaperMistake {
  question_id: string; topic: string; error_type: string; summary: string; times: number;
}

export interface PaperMistakes {
  /** false while the mistakes are still being tagged after the grading (G 7.1). */
  ready: boolean;
  items: PaperMistake[];
}

/** One circled answer: the question number printed on the paper and the options marked. */
export interface CircledAnswer { label: string; selected_options: string[] }

export interface PageConfirm {
  role: FileRole; file: string; page: number; text: string;
  /** Answer pages: the circled answers as the learner checked them. */
  choices?: CircledAnswer[];
  /** Questions in doubt the learner looked at. */
  checked?: string[];
}

async function appendFiles(form: FormData, field: UploadRole, files: File[]) {
  // G 6.2: large photos are made smaller first; order is kept
  for (const file of await Promise.all(files.map(shrinkImage))) form.append(`${field}_files`, file);
}

const submissionPath = (submissionId: string) => `/exams/submissions/${submissionId}`;

async function requireExamApi<T>(request: Promise<T>): Promise<T> {
  try {
    return await request;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && error.message === "Not Found") {
      throw new ApiError("Phiên bản máy chủ đang kết nối chưa có tính năng chấm bài.", error.status);
    }
    throw error;
  }
}

export const examApi = {
  history: () => requireExamApi(httpClient.get<SubmissionSummary[]>("/exams/history")),
  mistakes: () => requireExamApi(httpClient.get<QuestionsToRedo>("/exams/mistakes")),
  /** null puts the question back on the list. */
  markMistake: (id: string, done: MistakeDone | null) => httpClient.put<unknown>(`/exams/mistakes/${id}`, { done }),
  /** Separate question paper and work, or (`combined`) work done on the paper itself. */
  async personal(exam: File[], answer: File[], official: File[], combined: File[] = []) {
    const form = new FormData();
    await appendFiles(form, "exam", exam);
    await appendFiles(form, "answer", answer);
    await appendFiles(form, "official", official);
    await appendFiles(form, "combined", combined);
    return requireExamApi(httpClient.post<Submission>("/exams/submissions", form));
  },
  submission: (id: string) => httpClient.get<Submission>(submissionPath(id)),
  /** The paper with its photos and its mistakes. */
  remove: (id: string) => httpClient.delete<unknown>(submissionPath(id)),
  paperMistakes: (id: string) => httpClient.get<PaperMistakes>(`${submissionPath(id)}/mistakes`),
  regradePersonal: (submission: Submission) => requireExamApi(
    httpClient.post<Submission>(`${submissionPath(submission.id)}/regrade`, { revision: submission.revision }),
  ),
  /** Grade again from the learner's checked readings (no photo re-read). */
  confirmPages: (submission: Submission, pages: PageConfirm[]) => requireExamApi(
    httpClient.post<Submission>(`${submissionPath(submission.id)}/confirm-pages`, { revision: submission.revision, pages }),
  ),
  /** "Nhờ AI sửa": the reading corrected as the learner asks (text only, not saved). */
  fixReading: (submission: Submission, text: string, instruction: string) => requireExamApi(
    httpClient.post<{ text: string }>(`${submissionPath(submission.id)}/fix-reading`, { text, instruction }),
  ).then((answer) => answer.text),
  file: (submissionId: string, fileId: string) => httpClient.getBlob(`${submissionPath(submissionId)}/files/${fileId}`),
};
