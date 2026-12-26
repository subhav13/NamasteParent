/** One sound at a time, across the whole app: whatever starts, every other player pauses. */

export function hush(page: Document, except?: EventTarget | null) {
  for (const player of page.querySelectorAll<HTMLMediaElement>("audio, video")) if (player !== except) player.pause();
}

export function oneSoundAtATime(page: Document): () => void {
  const started = ({ target }: Event) => hush(page, target);
  // `play` does not bubble. The capture phase hears it wherever the player is.
  page.addEventListener("play", started, true);
  return () => page.removeEventListener("play", started, true);
}
