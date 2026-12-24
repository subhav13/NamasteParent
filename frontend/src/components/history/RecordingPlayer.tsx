"use client";

import { Play, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

interface Props {
  parentId: string;
  logId: string;
  onDeleted: () => void;
}

/** The API only accepts the token as a header, so the audio is fetched and played from a blob URL. */
export function RecordingPlayer({ parentId, logId, onDeleted }: Props) {
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!url) return;
    return () => URL.revokeObjectURL(url);
  }, [url]);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const blob = await api.getRecording(parentId, logId);
      if (mounted.current) setUrl(URL.createObjectURL(blob));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the recording.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {url ? (
          <audio controls autoPlay src={url} className="min-h-11 w-full min-w-0" aria-label="Call recording" />
        ) : (
          <button type="button" className={styles.secondary} onClick={load} disabled={loading}>
            <Play size={16} aria-hidden="true" /> {loading ? "Loading…" : "Play recording"}
          </button>
        )}
        <button type="button" className={styles.quiet} onClick={() => setConfirming(true)}>
          <Trash2 size={16} aria-hidden="true" /> Delete recording
        </button>
      </div>
      {error && <ErrorNote message={error} />}
      {confirming && (
        <ConfirmDialog
          title="Delete recording?"
          message="The audio is removed permanently. The summary and transcript stay."
          confirmLabel="Delete recording"
          onConfirm={async () => {
            await api.deleteRecording(parentId, logId);
            setUrl("");
            onDeleted();
          }}
          onClose={() => setConfirming(false)}
        />
      )}
    </div>
  );
}
