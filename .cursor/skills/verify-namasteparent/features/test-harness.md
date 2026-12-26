# The harness itself

A check that plays a recording must not play it through the maintainer's speakers.

## Sub-features

- `scripts/browsers.py` is the one place a browser is started, Chrome or WebKit. Every page has each audio and video
  element muted, at volume 0, before the page's own scripts run. Chrome is also told `--mute-audio`, which WebKit
  does not have. Chromium is given a fake microphone that hears a tone, for voice notes.
- `others_that_start_browsers` fails on any other file that starts one. `pytest` runs it in CI
  (`backend/tests/test_quiet_browsers.py`), and the leg runs it too.
- `scripts/check_documents_live.py`, which draws its pages in a browser, starts it from there.

## Driving it with verify.py

```bash
python $V drive test-harness
```

| Leg | Path |
| --- | --- |
| `harness-quiet` | In Chrome and in WebKit: the demo's first tap plays the recording, muted; a player never put on the page, one that starts itself and one turned back up stay muted; and no other file starts a browser |

## Gotchas

- WebKit comes with Playwright: `playwright install webkit`. Its version follows the Playwright version installed.
- Silence is observed from `muted` and `volume`, not from the speakers.
