# Dashboard family status

The dashboard answers one question: should I ring them now, and what about?

## Sub-features

- A "Call <name>" card: at most three reasons to ring, each with the day it came from and a first sentence, or
  "Nothing worrying" and something nice to ask about.
- A grey "No recent check-in" card once the last check-in is more than 48 hours old.
- A note that the newest call did not reach them, even when an older one did.
- "Call <name> yourself", a `tel:` link to the parent's own number.
- "Seven days at a glance": a row a day, where "no call", "no answer", "not asked" and "missed" differ.
- The family's own calls, counted once a day against a weekly goal (`routers/family_calls.py`), and a note for the
  rest of the family with no phone number or medicine strength (`lib/careNote.ts`).
- Under each worry, the line the parent said, or that none says it (`services/evidence.py`, `lib/herWords.ts`).
- Under the family's own calls, one line of the parent's from the week that is meant for them.
- The card's first sentence is one of 25 (`lib/sentences.ts`), ready in their language or translated when asked.
  The server sends a line number and never words.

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

| Leg | Path |
| --- | --- |
| `ui-dashboard-status`, `ui-dashboard-stale-status` | A good day, and news that is too old to call good |
| `ui-care-brief` | A worry on two days and one on a single day, days without a call, a dose not answered for and named on a card that is not green, a miss told a day late, a first sentence ready in Tamil and another translated and heard, both marked as machine translated, their line for the family with one tap writing the short answer and what was asked, a call counted, the goal, the family note, a phone, and the button to call when the history cannot be loaded |
| `ui-care-truth` | A bad night is never green, urgent words outlast an ordinary call until a talk after them, a fall is urgent, more days than the aim, a tab left open, a blank medicine name, being alone, the parent's quoted words, a short answer with its question, a found line outlasting a later call |
| `api-family-calls` | Once a day, no days to come, another account refused, the goal, taking a day back |
| `api-note-evidence` | A call ends against stand-ins for Sarvam 105B and the Decisions API: the parent's line for a worry, only their lines offered and each with what it answered, a worry said twice, unsure, refused, malformed, switched off; the line for the family, never the companion's, also with no worry; a check cut short is not waited for after ten minutes |

Proof: `screenshots/care-note.png`, `screenshots/dashboard-status.png`, `screenshots/dashboard-stale.png`, and the seeded
`call_logs` rows under `db_before` in `results.json`.

## Gotchas

- History is seeded through `/__verify__/seed/call_logs`, so these legs prove how results are
  shown, not how a call produces them.
- "Today" and "Yesterday" are in the parent's time zone. A check-in seeded two hours ago can be
  either, and the leg accepts both.
- The accessible name of a list button is built from several elements: match a pattern, not an
  exact string.
- The dashboard is the static export, so a code change needs a new `launch` to show.
