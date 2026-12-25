/** Whether this tab shows the demo. Kept apart from the sign-in, which it never touches. */

const KEY = "namasteparent.demo";

type FlagStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function createDemoMode(storage: () => FlagStorage | null) {
  // Used when the browser refuses to store anything: the demo then ends with a reload.
  let memory = false;
  const attempt = <T>(action: (store: FlagStorage) => T): T | null => {
    try {
      const store = storage();
      return store ? action(store) : null;
    } catch {
      return null;
    }
  };

  return {
    isOn: (): boolean => memory || attempt((store) => store.getItem(KEY)) === "on",
    start(): void {
      memory = true;
      attempt((store) => store.setItem(KEY, "on"));
    },
    stop(): void {
      memory = false;
      attempt((store) => store.removeItem(KEY));
    },
  };
}

export const demo = createDemoMode(() => (typeof window === "undefined" ? null : window.sessionStorage));

/** Leaves the demo. The page reloads, so nothing changed in it stays behind. */
export function exitDemo(): void {
  demo.stop();
  window.location.replace("/");
}
