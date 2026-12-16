"use client";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { Quiz } from "@/features/quiz/types";
import type { QuizController } from "@/features/quiz/hooks/use-quizzes";
import { MistakesPanel } from "../components/mistakes-panel";
import { PersonalExams } from "../components/personal-exams";
import { OpenQuiz } from "../components/practice-topic";

export function EssayPage({ quizzes, onViewQuiz }: {
  quizzes: QuizController;
  onViewQuiz: (quiz: Quiz, opts?: { autoStart?: boolean }) => void;
}) {
  // A quiz just made on a topic joins the learner's quizzes, then opens ready to do.
  function openQuiz(quiz: Quiz) {
    const known = () => quizzes.store.getSnapshot().quizzes.find((item) => item.backendId === quiz.backendId);
    if (!known()) {
      quizzes.store.create({
        subjectId: quiz.subjectId, title: quiz.title, difficulty: quiz.difficulty, source: "shared",
        conversationId: null, questions: quiz.questions, backendId: quiz.backendId,
      });
    }
    const opened = known();
    if (opened) onViewQuiz(opened, { autoStart: true });
  }

  return (
    <div className="page">
      <Tabs defaultValue="files">
        <div className="view-head title-row">
          <div>
            <h1>Chấm bài</h1>
            <p>Chấm trắc nghiệm và tự luận, xem cách sửa từng câu.</p>
          </div>
          <TabsList className="segmented" aria-label="Chấm bài">
            <TabsTrigger value="files">Gửi tệp</TabsTrigger>
            <TabsTrigger value="mistakes">Câu cần làm lại</TabsTrigger>
          </TabsList>
        </div>
        <OpenQuiz.Provider value={openQuiz}>
          <TabsContent value="files"><PersonalExams /></TabsContent>
          <TabsContent value="mistakes"><MistakesPanel /></TabsContent>
        </OpenQuiz.Provider>
      </Tabs>
    </div>
  );
}
