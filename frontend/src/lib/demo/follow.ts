/**
 * Keeps what is happening in a call on the screen while the visitor watches: on a phone the later
 * stages of the timeline are below the edge. It only ever scrolls down, by as little as it can, and
 * stops as soon as the visitor scrolls for themselves. Smooth or not follows the page's own style,
 * which is smooth only for those who have not asked for less motion.
 */

import { useEffect, useRef, type RefObject } from "react";

const MARGIN = 8;
const SCROLL_KEYS = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "]);

/**
 * How far down to go, in pixels. `reach` is brought on screen without pushing `keep` off the top.
 * `must` comes on screen even if `keep` has to go.
 */
export function downBy(height: number, keep: number, reach: number, must = -Infinity): number {
  return Math.max(0, must - height, Math.min(reach - height, keep));
}

/**
 * `list` holds the stages in order, the last one being what the call left behind, and `step` is the
 * one now. At the last, what is under the note (`[data-onward]`) is brought up too where there is
 * room for it. `below` changes when that grows, after the sound has ended, and it is followed again.
 */
export function useFollow(list: RefObject<HTMLOListElement | null>, step: number, wanted: boolean, below: number) {
  const watching = useRef(true);

  useEffect(() => {
    const theirs = () => {
      watching.current = false;
    };
    const key = (event: KeyboardEvent) => {
      // Space on a button presses it.
      if (SCROLL_KEYS.has(event.key) && !(event.key === " " && (event.target as Element).closest?.("button, summary, a"))) theirs();
    };
    // A press on the scrollbar is a scroll too.
    const bar = (event: PointerEvent) => {
      if (event.clientX >= document.documentElement.clientWidth) theirs();
    };
    window.addEventListener("wheel", theirs, { passive: true });
    window.addEventListener("touchmove", theirs, { passive: true });
    window.addEventListener("keydown", key);
    window.addEventListener("pointerdown", bar);
    return () => {
      window.removeEventListener("wheel", theirs);
      window.removeEventListener("touchmove", theirs);
      window.removeEventListener("keydown", key);
      window.removeEventListener("pointerdown", bar);
    };
  }, []);

  useEffect(() => {
    // Played from the beginning: they are watching again.
    if (step === 0) watching.current = true;
    const stages = list.current?.children;
    if (!wanted || !watching.current || !stages?.length) return;
    const box = (element: Element) => element.getBoundingClientRect();
    const height = window.innerHeight - MARGIN;
    const last = stages.length - 1;
    let top: number;
    if (step < last) {
      const now = box(stages[step]);
      top = downBy(height, now.top - MARGIN, now.bottom);
    } else {
      const note = box(stages[last]);
      const reply = box(stages[last - 1]);
      const onward = list.current!.closest("section")?.querySelector("[data-onward]");
      top = downBy(height, reply.top - MARGIN, onward ? box(onward).bottom : note.bottom, note.bottom);
    }
    if (top > 0) window.scrollBy({ top });
  }, [list, step, wanted, below]);
}
