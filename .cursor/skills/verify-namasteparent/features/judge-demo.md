# The demo

The shipped dashboard with three invented people, answered from recorded data in the browser. No account, no server.

## Sub-features

- The landing page plays a captioned call in one click, and downloads no sound or words before that.
- "Try the live demo" on the landing and sign-in pages; `/demo` opens a story in six steps (`lib/demo/story.ts`): yesterday's note, the prescription, the visitor's own confirmation, what Asha will then be told (`lib/nextCall.ts`, checked against the server's `CallPlan`), the recorded call with how it works and the slips caught, and the card to ring about.
- Every request of the dashboard is answered by `demoFetch`; one it does not know fails instead of reaching a server.
- Whole calls to listen to, notes in 11 languages, a sample prescription, ready sentences from the table of 25.
- Basanti's missed tablet is asked in Asha's own voice, a stretch of the recording; Sunita's card has one line of hers for the family, picked by hand.
- What it cannot do (adding, uploading) says so. Where a number would be dialled, it says that this is where you ring.
- A story in order: a call marked `needs` is shown once that document is confirmed.

Code: `frontend/src/lib/demo/`, `src/app/demo/`, `src/components/demo/`; sounds and the sample page in `frontend/public/demo/`.

## Driving it with verify.py

```bash
python $V drive judge-demo
```

| Leg | Path |
| --- | --- |
| `ui-judge-demo` | On a 360 px phone: a call played on the landing page, the six steps by keyboard, a medicine switched off and on again, the note in Hindi. Asha's question heard from where she asks to where she stops, and again. Then the dashboard from a fresh load: a call played, a note in Bengali, no medicine named until the prescription is confirmed, then the call that asks, a sentence in Odia, exit |

## Gotchas

- The browser refuses every request to the API and records it, so "nothing was asked" is observed, not assumed.
- `data.json` and the sounds come from `scripts/check_calls_live.py --people scripts/demo_people.json --save DIR` and the page
  from `scripts/check_documents_live.py --out DIR demo`. What was said is never edited by hand: the demo says nobody did.
- `trace.json` (what the code sends each Sarvam product, and the slips) is written by `scripts/build_demo_trace.py`; the English under each turn of a recording is our own, typed into `data.json`. `pytest` checks both.
- What the app makes of each call is rewritten by `scripts/rebuild_demo.py`, and `pytest` fails if it is out of
  date. An answer added by hand carries `marked_by_hand`, which the dashboard shows.
- Nothing here shows that the recorded words still match what the current prompts would produce. They do not in
  two places, which the README's known limits name.
