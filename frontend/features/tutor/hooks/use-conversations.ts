"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { Subject } from "@/features/subjects/types";
import { createConversationStore } from "../services/conversation-store";
import { chatApi, getDemoConversations } from "../services/chat-api";
import { classifyQuestion, titleFromQuestion } from "../services/classify-question";
import { removeChatImages } from "../services/chat-images";
import { saveChatAttachments } from "../services/chat-attachments";
import { documentApi, waitForDocumentIndexed } from "@/features/subjects/services/document-api";
import type { ChatImage, ChatMessage, ChatRequest, Conversation } from "../types";

/** Longest question the server accepts (every earlier message is re-sent with
 * each later question; longer material belongs in an attached PDF). */
export const MAX_QUESTION_CHARS = 8000;
export const QUESTION_TOO_LONG = "Câu hỏi tối đa 8.000 ký tự (khoảng 2,5 trang). Nội dung dài hơn, bạn hãy đính kèm file PDF.";

const nowTime = () => new Date().toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });

/**
 * @param userId Scopes the localStorage key so chat history doesn't leak
 * between accounts sharing the same browser (see createConversationStore).
 */
/** Conversations fetched from the server at a time. */
const PAGE = 50;

export function useConversations(userId: string) {
  const store = useMemo(() => createConversationStore(() => window.localStorage, userId), [userId]);
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  const inFlight = useRef(new Set<string>());
  const submittedDraft = useRef<number | null>(null);
  const [pending, setPending] = useState<string[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  // How many conversations the server has, and how many of them (newest
  // first) have been fetched: "Tải thêm" asks for the next page.
  const [serverTotal, setServerTotal] = useState(0);
  const [serverLoaded, setServerLoaded] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);

  // Check if we should use API mode
  const isDemoMode = typeof window !== "undefined" &&
    !process.env.NEXT_PUBLIC_API_BASE_URL &&
    !sessionStorage.getItem("jarvis.auth.token");

  useEffect(() => {
    store.hydrate();

    // Load conversations from API if in API mode
    if (!isDemoMode) {
      loadConversations();
    }
  }, [store, isDemoMode]);

  async function loadConversations() {
    try {
      const result = await chatApi.listConversations({ limit: PAGE });
      // Upsert each server conversation. A server row only carries metadata
      // + message_count, so it must NOT wipe the local messages that the
      // user already has in this tab; it only fills in what's missing.
      result.conversations.forEach((conv) => store.mergeConversation(conv));
      setServerTotal(result.total);
      setServerLoaded((count) => Math.max(count, result.conversations.length));
    } catch (err) {
      console.error("Failed to load conversations:", err);
    }
  }

  /** The next page of older conversations from the server. */
  async function loadMore() {
    if (isDemoMode || loadingMore) return;
    setLoadingMore(true);
    try {
      const result = await chatApi.listConversations({ limit: PAGE, offset: serverLoaded });
      result.conversations.forEach((conv) => store.mergeConversation(conv));
      setServerTotal(result.total);
      setServerLoaded((count) => count + result.conversations.length);
    } catch (err) {
      console.error("Failed to load more conversations:", err);
    } finally {
      setLoadingMore(false);
    }
  }

  /** Conversations on the server whose title contains `query`, added to the
   * list so older ones not fetched yet can be found too. Best-effort. */
  async function search(query: string) {
    if (isDemoMode || !query.trim()) return;
    try {
      const result = await chatApi.listConversations({ q: query.trim(), limit: PAGE });
      result.conversations.forEach((conv) => store.mergeConversation(conv));
    } catch (err) {
      console.error("Failed to search conversations:", err);
    }
  }

  // Load a server-side conversation's messages into the local store (used when
  // the user opens a conversation pulled from the list without its message
  // bodies, or one the server has more messages for - continued elsewhere).
  // No-op when the local copy is already complete.
  async function loadMessages(id: string) {
    if (isDemoMode) return;
    const local = store.getSnapshot().conversations.find((c) => c.id === id);
    if (local && local.messages.length > 0 && local.messages.length >= (local.messageCount ?? 0)) return;
    try {
      // The endpoint returns messages oldest-first, capped at 100. For long
      // conversations the interesting part is the LAST 100, so when the total
      // is bigger, re-fetch with an offset to window onto the tail.
      const page = await chatApi.getMessages(id, { limit: 100 });
      const messages =
        page.total > page.messages.length
          ? (await chatApi.getMessages(id, { limit: 100, offset: page.total - 100 })).messages
          : page.messages;
      // Attachments/sources live only in the local copy - keep the local
      // version of any message the server also has (same role + content).
      const localByKey = new Map<string, ChatMessage[]>();
      for (const message of local?.messages ?? []) {
        const key = `${message.role}\u0000${message.content}`;
        localByKey.set(key, [...(localByKey.get(key) ?? []), message]);
      }
      store.setMessages(id, messages.map((message) => localByKey.get(`${message.role}\u0000${message.content}`)?.shift() ?? message));
    } catch (err) {
      console.error("Failed to load messages:", err);
    }
  }

  /** Retry data per conversation, kept after a failed answer ("Gửi lại"). */
  const retries = useRef<Record<string, { request: ChatRequest; userMessageId?: string }>>({});
  const [retryable, setRetryable] = useState<string[]>([]);
  const [statuses, setStatuses] = useState<Record<string, string>>({});
  const [streaming, setStreaming] = useState<string[]>([]);
  const setStatus = (id: string, text: string) => setStatuses((current) => ({ ...current, [id]: text }));

  function markRetry(id: string, info: { request: ChatRequest; userMessageId?: string } | null) {
    if (info) retries.current[id] = info;
    else delete retries.current[id];
    setRetryable(Object.keys(retries.current));
  }

  function buildRequest(conversation: Conversation, question: string, files: ChatImage[], isNew: boolean): ChatRequest {
    return {
      conversation_id: conversation.id,
      content: question,
      subject_id: conversation.subjectId ?? undefined,
      mode: "chat",
      ...(files.length ? { attachment_ids: files.map((file) => file.id) } : {}),
      // A new conversation is named on the server too, so search finds it.
      ...(isNew ? { title: conversation.title } : {}),
    };
  }

  /**
   * Ask the server for the answer and show it as it is written. Returns the
   * conversation's id (the server's, once it has one). On failure nothing is
   * kept of the partial answer, and "Gửi lại" is offered.
   */
  async function streamAnswer(localId: string, request: ChatRequest): Promise<string> {
    let id = localId;
    const answerId = `a-${crypto.randomUUID()}`;
    let text = "";
    let shown = false;
    markRetry(id, { request });
    try {
      const result = await chatApi.streamChat(request, {
        onStart: (start) => {
          if (start.conversation_id !== id) {
            store.updateConversationId(id, start.conversation_id);
            delete retries.current[id];
            inFlight.current.add(start.conversation_id);
            setPending([...inFlight.current]);
            id = start.conversation_id;
          }
          markRetry(id, { request: { ...request, conversation_id: id }, userMessageId: start.user_message_id });
        },
        onStatus: (status) => setStatus(id, status),
        onDelta: (piece) => {
          text += piece;
          if (!shown) {
            shown = true;
            setStatus(id, "");
            setStreaming((current) => [...current, id]);
            store.append(id, { id: answerId, role: "assistant", content: text, timestamp: nowTime() });
          } else {
            store.updateMessage(id, answerId, { content: text }, false);
          }
        },
      });
      const final = {
        content: result.message.content,
        sources: result.sources.length ? result.sources : undefined,
        grounded: result.grounded,
      };
      if (shown) store.updateMessage(id, answerId, final);
      else store.append(id, { id: answerId, role: "assistant", timestamp: nowTime(), ...final });
      markRetry(id, null);
      return id;
    } catch (error) {
      if (shown) store.removeMessage(id, answerId);
      setErrors((current) => ({ ...current, [id]: error instanceof Error ? error.message : "Không trả lời được. Bạn thử lại nhé." }));
      return id;
    } finally {
      setStatus(id, "");
      setStreaming((current) => current.filter((item) => item !== id));
    }
  }

  async function send(id: string | null, text: string, subjects: Subject[], files: File[] = []) {
    const question = text.trim() || (files.length ? "Hỏi về tệp đính kèm" : "");
    const origin = store.getSnapshot();
    const key = id ?? `draft:${origin.draftRevision}`;
    if (!origin.ready || !question || inFlight.current.has(key)) return false;
    if (question.length > MAX_QUESTION_CHARS) {
      setErrors((current) => ({ ...current, [key]: QUESTION_TOO_LONG }));
      return false;
    }
    if (id === null) {
      if (submittedDraft.current === origin.draftRevision) return false;
    }
    inFlight.current.add(key);
    setPending([...inFlight.current]);
    setErrors((current) => ({ ...current, [key]: "" }));
    let images: ChatImage[] = [];
    let accepted = false;
    let finalId: string | null = null;
    try {
      images = await saveChatAttachments(files);
      const message: ChatMessage = {
        id: crypto.randomUUID(),
        role: "user" as const,
        content: question,
        images: images.filter((file) => file.type.startsWith("image/")),
        documents: images.filter((file) => !file.type.startsWith("image/")),
        timestamp: nowTime(),
      };
      const isNew = id === null;
      if (id === null) {
        const classification = classifyQuestion(question, subjects, origin.draftSubjectId);
        const current = store.getSnapshot();
        const activate = current.activeId === null && current.draftRevision === origin.draftRevision;
        id = store.create(titleFromQuestion(question), classification.subjectId, classification.classification, message, activate);
        submittedDraft.current = origin.draftRevision;
      } else {
        if (!store.getSnapshot().conversations.some((item) => item.id === id)) throw new Error("Cuộc hội thoại đã bị xóa.");
        store.append(id, message);
      }
      const conversation = store.getSnapshot().conversations.find((item) => item.id === id);
      if (!conversation || !id) throw new Error("Không thể gửi tin nhắn.");
      accepted = true;
      inFlight.current.add(id); setPending([...inFlight.current]);

      if (isDemoMode) {
        // No server in demo mode: a canned reply.
        const { generateTutorReply } = await import("../services/tutor.service");
        const reply = await generateTutorReply({
          conversationId: id,
          subjectId: conversation.subjectId,
          subjectName: subjects.find((subject) => subject.id === conversation.subjectId)?.name,
          messages: conversation.messages,
        });
        store.append(id, { id: crypto.randomUUID(), role: "assistant", content: reply, timestamp: nowTime() });
        return { conversationId: id, reply };
      }

      const request = buildRequest(conversation, question, images, isNew);
      // A PDF attached here is read on the server right after it was
      // uploaded (same pipeline as subject documents); wait for it, then the
      // server searches it on this and every later turn of the conversation.
      const pdfs = images.filter((file) => !file.type.startsWith("image/"));
      if (pdfs.length) {
        setStatus(id, "Đang đọc tài liệu…");
        try {
          await Promise.all(pdfs.map((file) => waitForDocumentIndexed(file.id)));
        } catch (error) {
          markRetry(id, { request });
          throw error;
        } finally {
          setStatus(id, "");
        }
      }

      // The subject's ready documents may ground the answer too: related
      // questions are answered from them (with sources), unrelated ones from
      // general knowledge - documents never block a question.
      if (conversation.subjectId) {
        const docs = await documentApi.list(conversation.subjectId).catch(() => []);
        const ready = docs.filter((doc) => doc.status === "ready").map((doc) => doc.id);
        if (ready.length) {
          request.mode = "rag";
          request.document_ids = ready;
        }
      }
      finalId = await streamAnswer(id, request);
      const answer = store.getSnapshot().conversations.find((item) => item.id === finalId)?.messages.at(-1);
      return { conversationId: finalId, reply: answer?.role === "assistant" ? answer.content : null };
    } catch (error) {
      if (!accepted) await removeChatImages(images).catch(() => undefined);
      setErrors((current) => ({ ...current, [accepted && id ? id : key]: error instanceof Error ? error.message : "Không thể gửi câu hỏi. Hãy thử lại." }));
      return accepted && id ? { conversationId: id, reply: null } : false;
    } finally {
      inFlight.current.delete(key);
      if (id) inFlight.current.delete(id);
      if (finalId) inFlight.current.delete(finalId);
      setPending([...inFlight.current]);
    }
  }

  /** "Gửi lại" after a failed answer: the same question, answered again
   * (not saved twice when the server already has it). */
  async function retry(id: string) {
    const info = retries.current[id];
    if (!info || inFlight.current.has(id)) return;
    inFlight.current.add(id);
    setPending([...inFlight.current]);
    setErrors((current) => ({ ...current, [id]: "" }));
    let finalId = id;
    try {
      const request = info.userMessageId ? { ...info.request, retry_message_id: info.userMessageId } : info.request;
      const attached = new Set(request.attachment_ids ?? []);
      const conversation = store.getSnapshot().conversations.find((item) => item.id === id);
      const waiting = (conversation?.messages.flatMap((message) => message.documents ?? []) ?? [])
        .filter((file) => attached.has(file.id));
      if (waiting.length) {
        setStatus(id, "Đang đọc tài liệu…");
        try {
          await Promise.all(waiting.map((file) => waitForDocumentIndexed(file.id)));
        } finally {
          setStatus(id, "");
        }
      }
      finalId = await streamAnswer(id, request);
    } catch (error) {
      setErrors((current) => ({ ...current, [finalId]: error instanceof Error ? error.message : "Không trả lời được. Bạn thử lại nhé." }));
    } finally {
      inFlight.current.delete(id);
      inFlight.current.delete(finalId);
      setPending([...inFlight.current]);
    }
  }

  async function remove(id: string) {
    store.remove(id);

    // Deleting the conversation on the server also removes its attachments.
    if (!isDemoMode) {
      try {
        await chatApi.deleteConversation(id);
      } catch (err) {
        console.error("Failed to delete conversation from API:", err);
      }
    }
  }

  return {
    ...state, store, pending, errors, send, remove, loadMessages,
    retry, statuses,
    /** Conversations whose last answer failed and can be sent again. */
    canRetry: (id: string) => retryable.includes(id),
    /** Conversations whose answer is appearing right now. */
    isStreaming: (id: string) => streaming.includes(id),
    loadMore, search, loadingMore,
    hasMore: !isDemoMode && serverLoaded < serverTotal,
    // Re-fetch the conversation list from the backend - `loadConversations`
    // otherwise only ever runs once, on this hook's own mount (which, since
    // it's instantiated once at LearningWorkspace and never remounts, means
    // a conversation created elsewhere on the backend afterwards - e.g. Lộ
    // trình "Học"'s own ask endpoint - would never show up without this.
    // Call when the Tutor tab becomes active (see learning-workspace.tsx).
    refresh: isDemoMode ? () => {} : loadConversations,
  };
}

export type ConversationsController = ReturnType<typeof useConversations>;
