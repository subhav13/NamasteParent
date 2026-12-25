# Add family and schedule

Adding a parent, choosing when the companion checks in, and asking for a check-in now.

## Sub-features

- Add a parent: name, what they call you, phone, daily time, time zone.
- Consent: nothing is saved until you confirm they are happy to receive calls.
- Change the daily call time.
- "Check in now": one manual call, counted against the parent's allowance.
- Manual calls are refused between midnight and 7 AM in the parent's time zone.

Code: `frontend/src/components/parents/`, `backend/app/routers/parents.py`,
`backend/app/routers/calls.py`, `backend/app/services/call_workers.py`.

## How to get to it (user POV)

On `/dashboard`: "Add parent" opens the form. On a parent: "Schedule" opens the call time,
"Check in now" calls them.

## Driving it with verify.py

```bash
python $V drive add-family-and-schedule
```

| Step | Selector or route |
| --- | --- |
| Open form | button `Add parent`, dialog `Add a parent` |
| Fields | labels `Their name`, `Your name, as they know you`, `Their phone number`, `Daily call time`, `Their time zone` |
| Consent | checkbox matching `I have asked them` |
| Schedule | button matching `Schedule\s*calls for <name>`, dialog `Calls for <name>`, button `Save time` |
| Check in now | button matching `Check in now\s*with <name>` |
| Night-time refusal | `POST /api/calls/trigger/{parent_id}` answers 400, nothing dialled, allowance unchanged |

Proof: screenshots `add-parent`, `change-schedule`, `check-in-now`; rows before and after in
`results.json`.

## Gotchas

- Calling hours use the real clock. Legs pick a real time zone where it is about 1 PM (or 3 AM
  for the refusal) instead of switching the rule off.
- Use only placeholder numbers such as `+919999900001`.
- Sign in with the harness account; the legs do this for you.
- "Check in now" records one dial on the fake dialler. No phone rings and no audio is involved.
