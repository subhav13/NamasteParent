# Local scheduler and retries

The in-process scheduler places the daily check-ins and rings again when nobody answers. A
mistake here means a parent's phone ringing when it should not.

## Sub-features

- A minute sweep that dials each due parent once, even if sweeps overlap.
- Unanswered calls are retried 12 minutes apart, five attempts at most.
- A call that was answered and then broke on our side is rung once more, no more.
- The Piopiy status webhook changes nothing without the right shared secret.

Code: `backend/app/services/local_scheduler.py`, `due_calls.py`, `call_manager.py`,
`backend/app/security/provider_webhooks.py`.

## How to get to it (user POV)

No screen. Set a daily call time; the parent is rung at that time, and the results show in the
call history.

## Driving it with verify.py

```bash
python $V drive local-scheduler-and-retries
```

| Leg | What it does | Passes when |
| --- | --- | --- |
| `api-no-duplicate-scheduled-calls` | five overlapping sweeps, then another | one dial, one call record |
| `api-webhook-signature` | `POST /api/calls/status-callback` with no, wrong, then right `x-webhook-secret` | 403, 403, 200; data changes only on the last |
| `api-no-answer-retry-cap` | answers `no-answer` to every attempt | attempts 1 to 5, no sixth, schedule moves to a later day |
| `api-dropped-call-rung-once-more` | marks the call answered, then `failed` | two dials, both `call_dropped` |

Proof: request status and latency, plus rows before and after, in `results.json`;
`transcripts/api.jsonl`.

## Gotchas

- The retry delay is shortened from 12 minutes to 1 second. The count and the rules are real;
  the 12 minute spacing is not proved here (backend tests cover it).
- The webhook check is a shared secret in a header, not a signature over the body. With
  `PIOPIY_WEBHOOK_SECRET` blank in development, webhooks are accepted without it.
- The database is the test suite's in-memory stand-in. Real Postgres constraints, row level
  security and two backend instances racing are not exercised.
- Waiting for "no more calls" needs a pause longer than the shortened retry delay.
