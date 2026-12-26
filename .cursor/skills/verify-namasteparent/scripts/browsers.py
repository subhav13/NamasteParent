"""Every browser in this repository is started here, and none of them makes a sound.

Playwright mutes headless Chrome by itself. It does not mute WebKit, so a check that plays a
recording in WebKit plays it through the maintainer's speakers. Every page, in either engine,
therefore has its sound turned off before its own scripts run, and Chrome is told to mute too.

`others_that_start_browsers` is the guardrail: a test and the `harness-quiet` leg fail if any
other file starts a browser of its own.
"""

import os
import re
import subprocess
from pathlib import Path

ENGINES = ("chromium", "webkit")
# A microphone that hears a tone, so that a voice note can be recorded with nobody speaking.
_CHROMIUM = ["--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]

# Runs in every page and frame before the page's own scripts.
SILENCE = """(() => {
  const hush = (media) => { media.muted = true; media.volume = 0; };
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () { hush(this); return play.apply(this, arguments); };
  const sweep = (node) => {
    if (node instanceof HTMLMediaElement) hush(node);
    else if (node.querySelectorAll) node.querySelectorAll("audio, video").forEach(hush);
  };
  new MutationObserver((changes) => changes.forEach((change) => change.addedNodes.forEach(sweep)))
    .observe(document, { childList: true, subtree: true });
  // A player's own button, and anything that turns the sound back on.
  for (const name of ["play", "volumechange"])
    document.addEventListener(name, ({ target }) => { if (!target.muted || target.volume) hush(target); }, true);
})();"""


class Quiet:
    """A browser whose every page is silent. There is no way from it to a page that is not."""

    def __init__(self, browser, engine: str):
        self._browser, self.engine = browser, engine

    def new_context(self, **options):
        context = self._browser.new_context(**options)
        context.add_init_script(SILENCE)
        return context

    def new_page(self, **options):
        return self.new_context(**options).new_page()

    def close(self) -> None:
        self._browser.close()


def start(playwright, engine: str = "chromium") -> Quiet:
    """A silent headless browser: "chromium" (else an installed Chrome) or "webkit"."""
    if engine == "webkit":
        return Quiet(playwright.webkit.launch(headless=True), engine)
    if engine != "chromium":
        raise ValueError(f"No such engine: {engine}")
    try:
        return Quiet(playwright.chromium.launch(headless=True, args=_CHROMIUM), engine)
    except Exception:  # no bundled Chromium: use an installed Chrome
        return Quiet(playwright.chromium.launch(channel="chrome", headless=True, args=_CHROMIUM), engine)


# --- the guardrail ------------------------------------------------------------

_CODE = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sh", ".yml", ".yaml")
_SKIPPED = {".git", "node_modules", ".venv", ".next", "out", "__pycache__", ".audit"}
_STARTS = re.compile(
    r"\.\s*launch(?:_persistent_context|PersistentContext|_server|Server)?\s*\("
    r"|\bconnect_over_cdp\b|\bconnectOverCDP\b|\bwebbrowser\.open"
    r"|\bpuppeteer\b|\bselenium\b|\bplaywright\s+(?:test|open|codegen|screenshot)\b"
    r"""|(?:\bfrom|\brequire\(|\bimport\()\s*["'](?:@playwright/|playwright|puppeteer)"""
    r"|--headless\b|\bGoogle Chrome\.app\b"
)


def _files(root: Path) -> list[Path]:
    """The repository's own files. A copy without git is walked instead."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=root, capture_output=True, text=True)
    if (root / ".git").exists() and listed.returncode == 0:
        return [root / name for name in listed.stdout.split("\0") if name]
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in _SKIPPED]
        found += [Path(folder) / name for name in names]
    return found


def others_that_start_browsers(root: Path) -> list[str]:
    """`file:line` of everything that would start a browser anywhere but here."""
    found = []
    for path in _files(root):
        if path.suffix not in _CODE or path.resolve() == Path(__file__).resolve() or not path.is_file():
            continue
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if _STARTS.search(line):
                found.append(f"{path.relative_to(root).as_posix()}:{number}")
    return sorted(found)
