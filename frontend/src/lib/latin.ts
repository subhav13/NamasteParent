/** A parent's language in English letters, which is how many of us type and read it. */

import { api } from "./api";

/** Null where Sarvam cannot do it. The sentence is shown without that line. */
export async function latinOf(text: string, language: string): Promise<string | null> {
  try {
    return (await api.transliterate(text, language)).text;
  } catch {
    return null;
  }
}
