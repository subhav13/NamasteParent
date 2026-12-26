/**
 * The demo's short exhibits promise twenty seconds each. This draws each one, counts its words and
 * adds its sound, so that one that grows fails CI instead of the promise. As in the story's own
 * count, a caption is read while its sound plays, and takes no time of its own.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { THINGS } from "../components/demo/MoreThings";

/** The pace the story's two minutes are counted at. */
const WORDS_A_MINUTE = 238;

const words = (markup: string) =>
  markup
    .replace(/<(\w+)[^>]*data-caption[^>]*>[^<]*<\/\1>/g, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&[#a-z0-9]+;/gi, "'")
    .split(/\s+/)
    .filter((word) => /[\p{L}\p{N}]/u.test(word)).length;

describe("the demo's short exhibits", () => {
  it("takes each at most twenty seconds", () => {
    assert.ok(THINGS.length > 0);
    for (const { title, sound, Exhibit } of THINGS) {
      const count = words(renderToStaticMarkup(createElement(Exhibit))) + title.split(/\s+/).length;
      const seconds = (count / WORDS_A_MINUTE) * 60 + sound;
      console.log(`${title}: ${count} words, ${Math.round(seconds)} s`);
      assert.ok(seconds <= 20, `"${title}" takes ${Math.round(seconds)} s`);
    }
  });
});
