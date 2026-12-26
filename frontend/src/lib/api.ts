import { createApiClient } from "./apiClient";
import { demo, exitDemo } from "./demo/mode";
import { session } from "./session";
import type {
  CallLog,
  CareDocument,
  DocumentConfirmation,
  DocumentKind,
  FamilyCalls,
  FamilyQuestion,
  HeardNote,
  NoteTranslation,
  Parent,
  ParentPayload,
  ParentUpdate,
  Profile,
  ProfileUpdate,
  Session,
  TrendPoint,
  TriggerCallResult,
} from "./types";

export function signOut(): void {
  if (demo.isOn()) exitDemo();
  else session.clear();
}

const client = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_API_URL ?? "",
  getToken: async () => (demo.isOn() ? null : session.get()),
  // The demo's answers are only downloaded by someone who opens it.
  fetchImpl: async (input, init) =>
    demo.isOn() ? (await import("./demo/server")).demoFetch(String(input), init) : fetch(input, init),
  onUnauthorized() {
    signOut();
    window.location.replace("/login");
  },
});

async function startSession(path: string, body: { email: string; password: string }) {
  demo.stop();
  const started = await client.request<Session>(path, { method: "POST", body, anonymous: true });
  session.set(started.access_token);
}

const parentPath = (id: string) => `/api/parents/${encodeURIComponent(id)}`;
const recordingPath = (parentId: string, logId: string) =>
  `${parentPath(parentId)}/recordings/${encodeURIComponent(logId)}`;

const questionsPath = (parentId: string) => `${parentPath(parentId)}/questions`;
const documentsPath = (parentId: string) => `${parentPath(parentId)}/prescriptions`;
const documentPath = (parentId: string, id: string) =>
  `${documentsPath(parentId)}/${encodeURIComponent(id)}`;

export const api = {
  register: (email: string, password: string) =>
    startSession("/api/auth/register", { email, password }),
  signIn: (email: string, password: string) => startSession("/api/auth/login", { email, password }),

  getProfile: () => client.request<Profile>("/api/user/profile"),
  updateProfile: (body: ProfileUpdate) =>
    client.request<unknown>("/api/user/profile", { method: "PATCH", body }),
  deleteAccount: () => client.request<void>("/api/user/account", { method: "DELETE" }),

  listParents: () => client.request<Parent[]>("/api/parents"),
  createParent: (body: ParentPayload) =>
    client.request<Parent>("/api/parents", { method: "POST", body }),
  updateParent: (id: string, body: ParentUpdate) =>
    client.request<unknown>(parentPath(id), { method: "PUT", body }),
  deleteParent: (id: string) => client.request<void>(parentPath(id), { method: "DELETE" }),
  pauseParent: (id: string, pausedUntil: string) =>
    client.request<unknown>(`${parentPath(id)}/pause`, {
      method: "POST",
      body: { paused_until: pausedUntil },
    }),
  resumeParent: (id: string) =>
    client.request<unknown>(`${parentPath(id)}/unpause`, { method: "POST" }),

  getCallLogs: (id: string) => client.request<CallLog[]>(`${parentPath(id)}/logs`),
  getTrends: (id: string) => client.request<TrendPoint[]>(`${parentPath(id)}/trends?days=30`),
  getRecording: (parentId: string, logId: string) =>
    client.requestBlob(recordingPath(parentId, logId)),
  deleteRecording: (parentId: string, logId: string) =>
    client.request<unknown>(recordingPath(parentId, logId), { method: "DELETE" }),

  /** A sentence of yours, spoken by Bulbul. Never a parent's words. */
  speak: (text: string, language: string) =>
    client.requestBlob("/api/speech", { method: "POST", body: { text, language } }),
  transliterate: (text: string, language: string) =>
    client.request<{ text: string }>("/api/transliterate", { method: "POST", body: { text, language } }),

  translate: (text: string, from: string, to: string) =>
    client.request<{ translated_text: string }>("/api/translate", {
      method: "POST",
      body: { text, source_language: from, target_language: to },
    }),
  translateNote: (parentId: string, logId: string, language: string) =>
    client.request<NoteTranslation>(
      `${parentPath(parentId)}/logs/${encodeURIComponent(logId)}/translation`,
      { method: "POST", body: { language } },
    ),

  listDocuments: (parentId: string) => client.request<CareDocument[]>(documentsPath(parentId)),
  /** The file's own name never leaves the browser. */
  readDocument: (parentId: string, kind: DocumentKind, language: string, file: Blob) =>
    client.request<CareDocument>(
      `${documentsPath(parentId)}?${new URLSearchParams({ kind, language })}`,
      { method: "POST", body: file },
    ),
  getDocument: (parentId: string, id: string) =>
    client.request<CareDocument>(documentPath(parentId, id)),
  confirmDocument: (parentId: string, id: string, body: DocumentConfirmation) =>
    client.request<CareDocument>(`${documentPath(parentId, id)}/confirm`, { method: "PUT", body }),
  deleteDocument: (parentId: string, id: string) =>
    client.request<void>(documentPath(parentId, id), { method: "DELETE" }),

  listQuestions: (parentId: string) => client.request<FamilyQuestion[]>(questionsPath(parentId)),
  /** A voice note, heard and checked. The server keeps none of it. */
  hearNote: (parentId: string, language: string, audio: Blob) =>
    client.request<HeardNote>(`${questionsPath(parentId)}/note?${new URLSearchParams({ language })}`, {
      method: "POST",
      body: audio,
    }),
  addQuestion: (parentId: string, body: { text: string; language: string; heard?: string }) =>
    client.request<FamilyQuestion>(questionsPath(parentId), { method: "POST", body }),
  removeQuestion: (parentId: string, id: string) =>
    client.request<void>(`${questionsPath(parentId)}/${encodeURIComponent(id)}`, { method: "DELETE" }),

  familyCalls: (id: string) => client.request<FamilyCalls>(`${parentPath(id)}/family-calls`),
  recordFamilyCall: (id: string, day: string) =>
    client.request<FamilyCalls>(`${parentPath(id)}/family-calls/${day}`, { method: "PUT" }),
  removeFamilyCall: (id: string, day: string) =>
    client.request<FamilyCalls>(`${parentPath(id)}/family-calls/${day}`, { method: "DELETE" }),

  callNow: (id: string) =>
    client.request<TriggerCallResult>(`/api/calls/trigger/${encodeURIComponent(id)}`, {
      method: "POST",
      body: { is_ad_hoc: true },
    }),
};
