/**
 * The pages are exported as plain HTML and can be seen before their scripts arrive. Until then a
 * press does nothing, and a form sends itself and comes back empty. So nothing that only a script can
 * answer may look ready: every button and field of every page is drawn disabled.
 */

import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { createElement, type ComponentType } from "react";
import { renderToStaticMarkup } from "react-dom/server";

// A build with a server has the sign-in form.
process.env.NEXT_PUBLIC_API_URL = "http://localhost:8001";

const APP = path.join(import.meta.dirname, "../app");
const pages = readdirSync(APP, { recursive: true, encoding: "utf-8" }).filter((name) => /(^|[\\/])page\.tsx$/.test(name));

/** What the page draws before any script has run. */
async function exported(page: string): Promise<string> {
  const { default: Page } = (await import(path.join(APP, page))) as { default: ComponentType };
  return renderToStaticMarkup(createElement(AppRouterContext.Provider, { value: {} as never }, createElement(Page)));
}

/** Every button and field that could be pressed or filled in: a disabled fieldset disables what it holds. */
const open = (markup: string) =>
  (markup.replace(/<fieldset[^>]*\sdisabled=""[\s\S]*?<\/fieldset>/g, "").match(/<(button|input|select|textarea)\b[^>]*>/g) ?? []).filter(
    (tag) => !/\sdisabled=""/.test(tag),
  );

describe("a page whose scripts have not arrived", () => {
  it("has the pages it says it looks at, sign-in with its form and the demo with its player", async () => {
    assert.ok(pages.length >= 5, pages.join());
    assert.match(await exported("login/page.tsx"), /<form/);
    assert.match(await exported("page.tsx"), /Play the moment/);
  });

  for (const page of pages) {
    it(`offers nothing to press or fill in: ${page}`, async () => {
      assert.deepEqual(open(await exported(page)), []);
    });
  }
});
