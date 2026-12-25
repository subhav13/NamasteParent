# The demo

The shipped dashboard with three invented people, answered from recorded data in the browser. No account, no server.

## Sub-features

- "Try the live demo" on the landing and sign-in pages; `/demo` opens it directly.
- Every request of the dashboard is answered by `demoFetch`; one it does not know fails instead of reaching a server.
- Whole calls to listen to, notes in 11 languages, a sample prescription, three ready sentences.
- What it cannot do (calling, adding, uploading) says so.
- A story in order: a call marked `needs` is shown once that document is confirmed.

Code: `frontend/src/lib/demo/`, `src/app/demo/`, `src/components/demo/`; sounds and the sample page in `frontend/public/demo/`.

## Driving it with verify.py

```bash
python $V drive judge-demo
```

| Leg | Path |
| --- | --- |
| `ui-judge-demo` | Landing page to family, a call played, a note in Bengali, no medicine named until the prescription is confirmed, then the call that asks, a sentence in Odia, a phone, exit |

## Gotchas

- The browser refuses every request to the API and records it, so "nothing was asked" is observed, not assumed.
- `data.json` and the sounds come from `scripts/check_calls_live.py --people scripts/demo_people.json --save DIR` and the page
  from `scripts/check_documents_live.py --out DIR demo`. What was said is never edited by hand: the demo says nobody did.
- What the app makes of each call is rewritten by `scripts/rebuild_demo.py`, and `pytest` fails if it is out of
  date. An answer added by hand carries `marked_by_hand`, which the dashboard shows.
- Nothing here shows that the recorded words still match what the current prompts would produce. They do not in
  two places, which the README's known limits name.
