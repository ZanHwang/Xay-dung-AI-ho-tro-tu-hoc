"use client";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { MistakesPanel } from "../components/mistakes-panel";
import { PersonalExams } from "../components/personal-exams";

export function EssayPage() {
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
            <TabsTrigger value="mistakes">Lỗi hay gặp</TabsTrigger>
          </TabsList>
        </div>
        <TabsContent value="files"><PersonalExams /></TabsContent>
        <TabsContent value="mistakes"><MistakesPanel /></TabsContent>
      </Tabs>
    </div>
  );
}
