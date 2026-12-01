import { httpClient } from "@/services/http-client";

// =============================================================================
// Classes (lớp học) API client.
// =============================================================================

export interface ClassRoom {
  id: string;
  name: string;
  code: string;
  teacher_id: string | null;
  students: number;
}

export const classesApi = {
  /** Classes the user teaches OR is enrolled in. */
  async list(): Promise<ClassRoom[]> {
    return httpClient.get<ClassRoom[]>("/classes/");
  },

  /** Teacher: create a class + auto-enroll the teacher. */
  async create(name: string): Promise<ClassRoom> {
    return httpClient.post<ClassRoom>("/classes/", { name });
  },

  /** Join a class by its 6-char code. */
  async join(code: string): Promise<ClassRoom> {
    return httpClient.post<ClassRoom>("/classes/join", { code });
  },
};
