import { ApiError, httpClient } from "@/services/http-client";

export type Points = number | string;
export type ExamKind = "multiple_choice" | "written" | "mixed";
export type FileRole = "exam" | "answer" | "official";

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
  role: FileRole;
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
}

export interface SubmissionSummary {
  id: string;
  title: string;
  // grading: the AI is still reading and grading it (ask again later);
  // failed: grading could not finish - analysis.reason says why.
  state: "grading" | "graded" | "needs_review" | "failed";
  kind: ExamKind | null;
  ai_total: Points | null;
  max_total: Points | null;
  created_at: string;
}

export interface Submission extends SubmissionSummary {
  revision: number;
  analysis: {
    reason: string;
    questions: Question[];
    answers: RecognizedAnswer[];
    grades: QuestionGrade[];
    review_items?: { id: string; reason: string }[];
    pages: {
      role: FileRole; file: string; page: number; text: string; readable: boolean;
      choices: { label: string; selected_options: string[] }[];
    }[];
  };
  files: ExamFile[];
}

function appendFiles(form: FormData, field: FileRole, files: File[]) {
  for (const file of files) form.append(`${field}_files`, file);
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
  personal(exam: File[], answer: File[], official: File[]) {
    const form = new FormData();
    appendFiles(form, "exam", exam);
    appendFiles(form, "answer", answer);
    appendFiles(form, "official", official);
    return requireExamApi(httpClient.post<Submission>("/exams/submissions", form));
  },
  submission: (id: string) => httpClient.get<Submission>(submissionPath(id)),
  regradePersonal: (submission: Submission) => requireExamApi(
    httpClient.post<Submission>(`${submissionPath(submission.id)}/regrade`, { revision: submission.revision }),
  ),
  file: (submissionId: string, fileId: string) => httpClient.getBlob(`${submissionPath(submissionId)}/files/${fileId}`),
};
