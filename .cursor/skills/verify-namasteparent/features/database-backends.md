# Database backends

The same schema and queries on a local SQLite file (default) and on Cloudflare D1 over its REST
API. A difference between them would only show in production.

## Sub-features

- Four family members at most, one active phone number each, everything gone with the account.
- A status change is claimed once, however many webhooks arrive.
- A waiting retry is stored, and survives a server restart.
- A call's result waits out an outage of up to 10 minutes.
- A lost database answer does not lose a retry or a refund, or repeat one.
- An outage answers 503, never signs anyone out, and blocks calls when the stop switch cannot be
  read.

Code: `backend/app/db/`, `backend/migrations/001_schema.sql`, `backend/app/database.py`.

## How to get to it (user POV)

No screen of its own: every page and call goes through it.

## Driving it with verify.py

```bash
python $V drive database-backends
```

| Leg | What it does | Passes when |
| --- | --- | --- |
| `api-database-rules` | adds members one by one and eight at once, deletes the account | 409 on a repeat number, exactly four, nothing left |
| `api-one-winner` | eight `no-answer` webhooks at once for one call | one `ok`, seven `already_finalized`, one retry |
| `api-restart-keeps-retry` | replaces the server process while a retry waits | retry dialled once, the old token still works |
| `api-database-outage` | database unreachable, then only the stop switch unreadable | 503s, no dial, then the due call goes out |
| `api-outage-at-call-end` | a call ends while the database is unreachable for 5 seconds | saved with its transcript, no new call |
| `api-lost-answer` | the answer to closing a call is lost, then again with eight webhooks at once | the retry rings, the manual call is refunded once |

## Gotchas

- **The D1 stand-in is not D1.** It enforces what Cloudflare documents (string parameters, at
  most 100, atomic batches, no `BEGIN`), over SQLite. Limits, latency, rate limiting and lost
  responses on the real service are not proved. `--live-d1` covers part of that.
- One server process is assumed: the lockout and the retry timers live in its memory.
- `python -m app.migrate` creates missing tables; it does not add columns to existing ones.
