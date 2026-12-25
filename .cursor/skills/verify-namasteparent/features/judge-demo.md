# The demo

The shipped dashboard with three invented people, answered from recorded data in the browser. No account, no server.

## Sub-features

- "Try the live demo" on the landing and sign-in pages; `/demo` opens it directly.
- Every request of the dashboard is answered by `demoFetch`; one it does not know fails instead of reaching a server.
- Whole calls to listen to, notes in 11 languages, a sample prescription, three ready sentences.
- What it cannot do (calling, adding, uploading) says so.

Code: `frontend/src/lib/demo/`, `src/app/demo/`, `src/components/demo/`; sounds and the sample page in `frontend/public/demo/`.

## Driving it with verify.py

```bash
python $V drive judge-demo
```

| Leg | Path |
| --- | --- |
| `ui-judge-demo` | Landing page to family, a call played, a note in Bengali, the prescription confirmed, a sentence in Odia, a phone, exit |

## Gotchas

- The browser refuses every request to the API and records it, so "nothing was asked" is observed, not assumed.
- `data.json` and the sounds come from `scripts/check_calls_live.py --people scripts/demo_people.json --save DIR` and the page
  from `scripts/check_documents_live.py --out DIR demo`. Do not edit them by hand: the demo says nobody did.
- Nothing here shows that the recorded data still matches what the current prompts would produce.
