# Dashboard family status

The dashboard answers one question: should I ring them now, and what about?

## Sub-features

- A "Call <name>" card: at most three reasons to ring, each with the day it came from and a first sentence, or
  "Nothing worrying" and something nice to ask about.
- A grey "No recent check-in" card once the last check-in is more than 48 hours old.
- A note that the newest call did not reach them, even when an older one did.
- "Call <name> yourself", a `tel:` link to the parent's own number.
- "Seven days at a glance": a row a day, where "no call", "no answer", "not asked" and "missed" differ.
- What to call about, the family's own calls and the note for the family have their own legs: see `care-brief`.

Code: `frontend/src/lib/brief.ts`, `frontend/src/components/brief/` and `parents/DetailPane.tsx`.

## How to get to it (user POV)

Sign in at `/login`, land on `/dashboard` ("Your family"), and select a parent in the list.

## Driving it with verify.py

```bash
python $V drive dashboard-family-status
```

| Step | Selector |
| --- | --- |
| Sign in | labels `Email`, `Password`; button `Sign in` (exact) |
| Dashboard loaded | heading `Your family` |
| Open a parent | button matching `^<name>\s*,? view details` |
| Detail pane | region `Details for <name>` |
| Status | region `Call <name>` or `Call <name> about this`, holding `Nothing worrying`, `No recent check-in`, … |
| Call yourself | link `Call <name> yourself` |

Proof: `screenshots/dashboard-status.png`, `screenshots/dashboard-stale.png`, and the seeded
`call_logs` rows under `db_before` in `results.json`.

## Gotchas

- History is seeded through `/__verify__/seed/call_logs`, so these legs prove how results are
  shown, not how a call produces them.
- "Today" and "Yesterday" are in the parent's time zone. A check-in seeded two hours ago can be
  either, and the leg accepts both.
- The accessible name of a list button is built from several elements: match a pattern, not an
  exact string.
- The dashboard is the static export, so a code change needs a new `launch` to show.
