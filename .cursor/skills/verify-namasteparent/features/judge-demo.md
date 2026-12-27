# The demo

The shipped dashboard with three invented people, answered from recorded data in the browser. No account, no server.

## Sub-features

- The landing page is the demo's first step: one tap plays 22 seconds of Basanti's call (a cut of the recording,
  `moment.json`, made by `scripts/cut_moment.py`) and shows who is at work while it plays. No sound or words are
  downloaded before the tap.
- On a small screen the page follows the call down (`lib/demo/follow.ts`), until the visitor scrolls for themselves.
- The call is older than the sentence check: the timeline gives the pause to the model, and the check's verdict as
  today's. "What if it says the wrong thing?" swaps in a real slip and shows the check replace it, as text.
- Everything folded is a `ui/Disclosure`, which has an arrow; a test fails on a `details` anywhere else.
- Before 9:45 the demo's clock (`lib/demo/clock.ts`) stands a minute after the story's call, so that the card and
  Asha's recorded question name the same morning.
- `/demo` is the story in four steps (`lib/demo/story.ts`): the moment, how she knew (the prescription and your
  confirmation), what reached Ananya (the note), and your turn (the card). "Play the whole call" and "Go to the
  dashboard" are on every step.
- One function (`lib/demo/fits.ts`) says whether what was confirmed fits the recorded call. Where it does not,
  the call is left out of the dashboard, and both the story and the Medicines tab offer "Use both, as recorded".
- `src/lib/budget.test.ts` draws every step, counts words and sound by both ways in (the landing page and
  `/demo`), and fails above 120 s or when more than 40 words come before the first play button. CI runs it.
- A build without `NEXT_PUBLIC_API_URL` offers "Run your own copy" and no sign-in.
- Every request of the dashboard is answered by `demoFetch`; one it does not know fails instead of reaching a server.
- Whole calls to listen to, notes in 11 languages, a sample prescription, ready sentences from the table of 25.
- What it cannot do (adding, uploading) says so. Where a number would be dialled, it says that this is where you ring.
- A story in order: a call marked `needs` is shown once that document is confirmed.
- The moment in other languages. `scripts/dub_demo.py` sends the demo's own clip to Content Studio
  (`services/dubbing.py`), one job for each speaker so that neither voice is cloned, and writes
  `public/demo/dubs.json`. The page asks for that list only after the original has been heard to its end, and offers
  each language that has a file, between the note and "How did she know?", so that all three are on screen when the
  sound ends. A dub can be paused. No dub has been made yet, so the list is empty and nothing is offered. No route of
  the app imports the dubbing code.
- A paid run can be finished. The job IDs are printed and written before either job is started, a look or a
  download that stumbles is tried again, and `--resume` downloads what is missing: it never makes or starts a job.
  Making, uploading and starting are sent once.
- A speaker's lines go in one file with silence between them, and the dub is cut only where it is truly silent,
  where the next line begins. A language with no such place is refused and Sarvam's files are kept.

Code: `frontend/src/lib/demo/`, `src/app/demo/`, `src/components/demo/`; sounds and the sample page in `frontend/public/demo/`.

## Driving it with verify.py

```bash
python $V drive judge-demo
```

| Leg | Path |
| --- | --- |
| `ui-judge-demo` | The CI budget test and `build_demo_trace.py --check`. On a 360 px phone: the moment played on the landing page to the note, a slip swapped in, "For engineers", the whole call, then the four steps. The moment on four screens at once (360×780 and 1280×720, by both ways in): the reply's English and the note are on screen with no scrolling, and a visitor who scrolled is left alone. Step 4 at seven in the morning. A medicine is left out and neither step 4 nor the dashboard blames it, then both are taken up as recorded, the note in Hindi, Asha's question heard from where she asks to where she stops, "We talked today". Then the dashboard from a fresh load: a call played, a note in Bengali, no medicine named until the prescription is confirmed, then the call that asks, a sentence in Odia, exit |
| `ui-no-server` | A second export built with no server address, served like Pages: no "Sign in" or "Get started", no sign-in form, and the demo still opens |
| `api-dubbing` | `dub_demo.py` as a person runs it, against a stand-in: the price and no request without a yes, another file refused, a job that says it will clone dropped before upload, then three languages (six files, one more than the API lists unasked) with no clone asked for, the key never sent to a storage address, each line where its original was and the pause kept. A failed look or download loses nothing, a stopped run is finished by `--resume` with nothing made or started, a job that never started is not started by it, and a first line 1.1 s too long is heard whole |
| `ui-dubbed-moment` | Lists of dubs of its own, never the real one. With none, nothing is offered. With two: nothing before the original ends, Hindi then English, the label, nothing downloaded before a tap, one sound at a time, the subtitle marked, pause, play on and hear again, a 360 px phone. On the same four screens, the note, her reply, both buttons and "How did she know?" are in view when the sound ends, with no scrolling. The dashboard's card says "not tried" with no dub and links to the moment with one |

## Gotchas

- The browser refuses every request to the API and records it, so "nothing was asked" is observed, not assumed.
- Content Studio is a stand-in that hands back the sound it was sent: it shows where each turn is put, not what a
  dub sounds like. Only `scripts/dub_demo.py` against Sarvam shows that, and it spends credits. `api-dubbing` needs a
  Mac, as the script does (`afconvert`).
- `data.json` and the sounds come from `scripts/check_calls_live.py --people scripts/demo_people.json --save DIR` and the page
  from `scripts/check_documents_live.py --out DIR demo`. What was said is never edited by hand: the demo says nobody did.
- `trace.json` (what the code sends each Sarvam product, and the slips) is written by `scripts/build_demo_trace.py`; the English under each turn of a recording is our own, typed into `data.json`. `pytest` checks both.
- What the app makes of each call is rewritten by `scripts/rebuild_demo.py`, and `pytest` fails if it is out of
  date. An answer added by hand carries `marked_by_hand`, which the dashboard shows.
- Nothing here shows that the recorded words still match what the current prompts would produce. They do not in
  two places, which the README's known limits name.
