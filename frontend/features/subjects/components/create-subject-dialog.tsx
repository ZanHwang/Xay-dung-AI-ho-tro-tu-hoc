"use client";

import { useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { accentToColor, COVER_OPTIONS, type CreateSubjectInput, type SubjectAccent } from "@/features/subjects/types";
import { CoverPicker } from "./cover-picker";
import { DocumentPicker } from "./document-picker";

type CreateSubjectDialogProps = {
  onCreate: (input: CreateSubjectInput, files: File[]) => Promise<unknown>;
  /** Custom button that opens the dialog (the blank notebook in the grid). */
  trigger?: React.ReactElement;
};

function randomCover(): SubjectAccent {
  return COVER_OPTIONS[Math.floor(Math.random() * COVER_OPTIONS.length)].accent;
}

export function CreateSubjectDialog({ onCreate, trigger }: CreateSubjectDialogProps) {
  const [open, setOpen] = useState(false);
  const [cover, setCover] = useState<SubjectAccent>("cyan");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function handleCreate() {
    if (!name.trim() || saving) return;
    setSaving(true); setError("");
    try {
      await onCreate({ name, description, color: accentToColor(cover) }, files);
      setName(""); setDescription(""); setFiles([]); setOpen(false);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Không thể tạo môn học. Hãy thử lại.");
    } finally { setSaving(false); }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!saving) { if (next) setCover(randomCover()); setOpen(next); setError(""); } }}>
      <DialogTrigger asChild>
        {trigger ?? (
          <Button>
            <Plus /> Tạo môn học
          </Button>
        )}
      </DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Tạo môn học mới</DialogTitle>
          <DialogDescription>
            Đặt tên và thêm tài liệu cho môn học mới.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <label className="field">
            Tên môn học
            <Input
              value={name}
              disabled={saving}
              onChange={(event) => setName(event.target.value)}
              className="input"
              placeholder="Ví dụ: Khai phá dữ liệu"
            />
          </label>
          <label className="field">
            Mô tả
            <Input
              value={description}
              disabled={saving}
              onChange={(event) => setDescription(event.target.value)}
              className="input"
              placeholder="Nội dung chính của môn học"
            />
          </label>
          <CoverPicker value={cover} onChange={setCover} disabled={saving} />
          <DocumentPicker files={files} onChange={setFiles} disabled={saving} />
          {error ? (
            <div role="alert" className="error-box">
              <p>{error}</p>
            </div>
          ) : null}
        </div>
        <DialogFooter>
          <Button
            variant="ghost"
            disabled={saving}
            onClick={() => setOpen(false)}
          >
            Hủy
          </Button>
          <Button
            onClick={() => void handleCreate()}
            disabled={!name.trim() || saving}
          >
            {saving ? "Đang lưu môn và tài liệu..." : "Tạo môn"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
