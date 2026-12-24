import { Loader2 } from "lucide-react";

export function Loading({ label }: { label: string }) {
  return (
    <p role="status" className="flex items-center justify-center gap-2 py-10 text-sm font-semibold text-slate-600">
      <Loader2 size={18} className="animate-spin" aria-hidden="true" />
      {label}
    </p>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm font-medium text-red-800">
      <span>{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="min-h-11 rounded-lg px-3 font-bold underline">
          Try again
        </button>
      )}
    </div>
  );
}

/** Stays mounted so screen readers announce each new message. */
export function StatusNote({ message }: { message: string }) {
  return (
    <p aria-live="polite" className={message ? "rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-900" : "sr-only"}>
      {message}
    </p>
  );
}
