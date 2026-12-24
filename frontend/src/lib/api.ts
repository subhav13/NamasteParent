import { createApiClient } from "./apiClient";
import { getSupabase } from "./supabase";
import type {
  CallLog,
  Parent,
  ParentPayload,
  ParentUpdate,
  Profile,
  ProfileUpdate,
  TrendPoint,
  TriggerCallResult,
} from "./types";

export async function signOut(): Promise<void> {
  // Local scope clears this browser even when the auth server cannot be reached.
  await getSupabase().auth.signOut({ scope: "local" });
}

const client = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_API_URL ?? "",
  async getToken() {
    const { data } = await getSupabase().auth.getSession();
    return data.session?.access_token ?? null;
  },
  async onUnauthorized() {
    await signOut();
    window.location.replace("/login");
  },
});

const parentPath = (id: string) => `/api/parents/${encodeURIComponent(id)}`;
const recordingPath = (parentId: string, logId: string) =>
  `${parentPath(parentId)}/recordings/${encodeURIComponent(logId)}`;

export const api = {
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

  callNow: (id: string) =>
    client.request<TriggerCallResult>(`/api/calls/trigger/${encodeURIComponent(id)}`, {
      method: "POST",
      body: { is_ad_hoc: true },
    }),
};
