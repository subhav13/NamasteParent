"""Every browser is started in one place, which turns its sound off. Nothing else may start one."""

import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / ".cursor/skills/verify-namasteparent/scripts"))

import browsers  # noqa: E402


def test_nothing_else_in_the_repository_starts_a_browser():
    assert browsers.others_that_start_browsers(REPOSITORY) == []


def test_it_would_notice(tmp_path):
    # Written in two halves, so that this file is not itself a thing the guardrail finds.
    starts = {
        "a.py": "playwright.webkit." + "launch()",
        "b.py": "getattr(playwright, engine)." + "launch(headless=True)",
        "c.py": "playwright.chromium." + "launch_persistent_context(folder)",
        "d.py": "import webbrowser; webbrowser." + "open(url)",
        "e.mjs": "import { chromium } from " + "'playwright'",
        "f.sh": "chrome --head" + "less --screenshot page.html",
    }
    for name, line in starts.items():
        (tmp_path / name).write_text(f"{line}\n")
    (tmp_path / "notes.md").write_text("playwright.webkit." + "launch() in a document is only words\n")
    assert browsers.others_that_start_browsers(tmp_path) == [f"{name}:1" for name in starts]


class _Engine:
    def __init__(self):
        self.asked = []

    def launch(self, **options):
        self.asked.append(options)
        return _Browser()


class _Browser:
    def new_context(self, **options):
        return _Context()


class _Context:
    def __init__(self):
        self.scripts = []

    def add_init_script(self, script):
        self.scripts.append(script)


def test_both_engines_are_silenced_before_any_page_script():
    playwright = type("P", (), {"chromium": _Engine(), "webkit": _Engine()})()
    for engine in browsers.ENGINES:
        context = browsers.start(playwright, engine).new_context()
        assert context.scripts == [browsers.SILENCE], engine
    assert "--mute-audio" in playwright.chromium.asked[0]["args"]
    assert "args" not in playwright.webkit.asked[0]  # WebKit has no such switch: the script is all it has
