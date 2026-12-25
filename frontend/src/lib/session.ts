/** The sign-in token, kept in this browser so that a reload stays signed in. */

const KEY = "namasteparent.token";

export type TokenStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function createSession(storage: () => TokenStorage | null) {
  // Used when the browser refuses to store anything: signed in until the page is closed.
  let memory: string | null = null;
  const listeners = new Set<() => void>();
  const notify = () => listeners.forEach((listener) => listener());

  return {
    get(): string | null {
      return memory ?? storage()?.getItem(KEY) ?? null;
    },
    set(token: string): void {
      memory = null;
      try {
        const store = storage();
        if (store) store.setItem(KEY, token);
        else memory = token;
      } catch {
        memory = token;
      }
      notify();
    },
    clear(): void {
      memory = null;
      storage()?.removeItem(KEY);
      notify();
    },
    subscribe(listener: () => void): () => void {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    /** Another tab signed in or out. A null key means all of storage was cleared. */
    changedElsewhere(key: string | null): void {
      if (key === KEY || key === null) notify();
    },
  };
}

function browserStorage(): TokenStorage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export const session = createSession(browserStorage);

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => session.changedElsewhere(event.key));
}
