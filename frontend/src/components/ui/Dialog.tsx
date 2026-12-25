"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";

interface DialogProps {
  title: string;
  onClose: () => void;
  side?: boolean;
  children: ReactNode;
}

/** A native modal dialog: the page behind is inert, Escape closes it and focus returns afterwards. */
export function Dialog({ title, onClose, side = false, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // The browser may close a dialog on its own; a stale event from a remount is ignored.
      onClose={() => {
        if (!ref.current?.open) onClose();
      }}
      className={`bg-white p-0 text-slate-900 shadow-2xl ${
        side
          ? "my-0 ml-auto mr-0 h-dvh max-h-dvh w-full max-w-md"
          : "m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-md rounded-3xl"
      }`}
    >
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-3">
        <h2 id={titleId} className="text-lg font-extrabold text-brand-navy">
          {title}
        </h2>
        <button type="button" onClick={onClose} aria-label="Close" className="flex size-11 shrink-0 items-center justify-center rounded-xl text-slate-600 hover:bg-slate-100">
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      <div className="p-5">{children}</div>
    </dialog>
  );
}
