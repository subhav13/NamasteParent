"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { hush } from "./oneSound";

/** Under the 30 seconds Dictate takes, by five. */
export const MAX_NOTE_SECONDS = 25;
const NO_MICROPHONE = "The microphone could not be used. Type your question instead.";

const never = () => () => {};
const supported = () => typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);

/** A voice note of at most `MAX_NOTE_SECONDS`. The microphone is let go as soon as it ends. */
export function useRecorder(onNote: (audio: Blob) => void, onFailure: (message: string) => void) {
  const possible = useSyncExternalStore(never, supported, () => false);
  const [recording, setRecording] = useState(false);
  const current = useRef<MediaRecorder | null>(null);
  const timer = useRef(0);

  const release = useCallback(() => {
    window.clearTimeout(timer.current);
    current.current?.stream.getTracks().forEach((track) => track.stop());
    current.current = null;
  }, []);

  const stop = useCallback(() => {
    if (current.current?.state === "recording") current.current.stop();
  }, []);

  const start = useCallback(async () => {
    hush(document); // what is playing would be in the note
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      onFailure(NO_MICROPHONE);
      return;
    }
    const recorder = new MediaRecorder(stream);
    const parts: Blob[] = [];
    recorder.ondataavailable = ({ data }) => parts.push(data);
    recorder.onstop = () => {
      release();
      setRecording(false);
      onNote(new Blob(parts, { type: recorder.mimeType || "audio/webm" }));
    };
    current.current = recorder;
    recorder.start();
    setRecording(true);
    timer.current = window.setTimeout(stop, MAX_NOTE_SECONDS * 1000);
  }, [onNote, onFailure, release, stop]);

  // Leaving the screen lets go of the microphone and sends nothing.
  useEffect(
    () => () => {
      if (current.current) current.current.onstop = null;
      stop();
      release();
    },
    [stop, release],
  );

  return { possible, recording, start, stop };
}
