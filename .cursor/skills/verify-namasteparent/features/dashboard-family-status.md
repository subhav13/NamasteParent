# Dashboard family status

The dashboard answers one question: should I ring them now, and what about?

## Sub-features

- A green "Latest check-in" card with when it happened and "Something to ask".
- A grey "No recent check-in" card once the last check-in is more than 48 hours old.
- A note that the newest call did not reach them, even when an older one did.
- "Call them yourself", a `tel:` link to the parent's own number.

Code: `frontend/src/lib/health.ts`, `frontend/src/components/HealthStatusHero.tsx`,
`frontend/src/components/parents/CallThemCard.tsx` and `DetailPane.tsx`.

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
| Status | heading `Latest check-in` or `No recent check-in` |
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
- The small round badge at the bottom left of screenshots is the Next.js development
  indicator, not part of the app.
