import type { CallLog, CallStatus, DynamicReschedule } from "./types";

export const POLL_INTERVAL_MS = 5000;

export type CallOutcome = "Completed" | "No answer" | "Rescheduled" | "In progress";

export function isActiveStatus(status: CallStatus): boolean {
  return status === "pending" || status === "in-progress" || status === "processing";
}

export function callOutcome(status: CallStatus, reschedule?: DynamicReschedule | null): CallOutcome {
  if (isActiveStatus(status)) return "In progress";
  if (reschedule) return "Rescheduled";
  return status === "completed" ? "Completed" : "No answer";
}

export function hasActiveCall(logs: Pick<CallLog, "status">[]): boolean {
  return logs.some((log) => isActiveStatus(log.status));
}

export function shouldPoll(logs: Pick<CallLog, "status">[], tabHidden: boolean): boolean {
  return !tabHidden && hasActiveCall(logs);
}

export function callKind(log: Pick<CallLog, "is_ad_hoc">): string {
  return log.is_ad_hoc ? "Extra call" : "Scheduled call";
}

export interface TranscriptTurn {
  speaker: "parent" | "companion";
  text: string;
}

export function parseTranscript(transcript: string | null | undefined): TranscriptTurn[] {
  const turns: TranscriptTurn[] = [];
  for (const line of (transcript ?? "").split("\n")) {
    const match = /^\s*(User|Assistant):\s*(.*)$/.exec(line);
    if (match) {
      turns.push({ speaker: match[1] === "User" ? "parent" : "companion", text: match[2] });
    } else if (line.trim()) {
      const last = turns.at(-1);
      if (last) last.text = `${last.text}\n${line.trim()}`;
      else turns.push({ speaker: "companion", text: line.trim() });
    }
  }
  return turns.filter((turn) => turn.text.trim());
}
