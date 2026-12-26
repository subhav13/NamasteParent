/** A parent's language in English letters, which is how many of us type and read it. */

import { api } from "./api";

const OTHER_SCRIPT = /(?!\p{Script=Latin})\p{Letter}/u;

/** A line already in English letters has nothing to be written again (#99). */
export const needsLetters = (text: string) => OTHER_SCRIPT.test(text);

/** For someone who asked: where Sarvam cannot do it, this throws the server's own words. */
export async function latinOf(text: string, language: string): Promise<string> {
  return (await api.transliterate(text, language)).text;
}

/** Each line that needs them, asked together, in the order given. */
export function lettersFor(
  texts: string[],
  ask: (text: string) => Promise<string>,
): Promise<(string | undefined)[]> {
  return Promise.all(texts.map(async (text) => (needsLetters(text) ? ask(text) : undefined)));
}

/**
 * A translation, and its English letters on their way. The words never wait for the letters, and
 * since nobody asked for those, nothing is said if they cannot be had: the letters are then null.
 */
export async function inTheirLanguage(text: string, from: string, to: string) {
  const { translated_text } = await api.translate(text, from, to);
  const latin =
    to !== "en-IN" && needsLetters(translated_text)
      ? latinOf(translated_text, to).catch(() => null)
      : null;
  return { text: translated_text, language: to, latin };
}
