# NamasteParent: Day 1 and early Day 2 plan

**Track:** Resolution 06, "Call Family More".
**Goal:** a judge can clone this repo, add their own keys, and have a Hinglish voice agent call a
parent on schedule, retry when nobody answers, and show the family a short check-in report.

This repository is a fresh, sanitized port. It carries no git history from any earlier codebase.

## Architecture

```
Next.js dashboard ──JWT──> FastAPI ──> Supabase (Postgres, Auth, RLS)
                             │
        scheduler tick ──────┤  cron.py picks parents whose call is due
   (in-process or cron)      │
                             ▼
                      Piopiy REST: place the outbound call
                             │
                             ▼  signaling socket: join_room
   phone audio ─> Silero VAD ─> Saaras v4 ─> Sarvam 105B ─> Bulbul v4 Flash ─> phone audio
                             │
                             ▼
          transcript ─> Sarvam 105B (JSON) ─> call log, daily metrics, rolling memory
```

## Decisions

| Decision | Reason |
| --- | --- |
| Rewrite the voice layer as small modules; do not port the old monolithic bot. | The old file is over 5,000 lines of Gemini Live workarounds. The hardening rules below are carried over; the workarounds are not. |
| Write thin Sarvam adapters on top of `piopiy-ai[sarvam]`. | `piopiy-ai` 0.6.1 predates the current models. It sends every `saaras*` model to the legacy translate-to-English socket, and sends Bulbul v2-only parameters to v4. Neither works for `saaras:v4` or `bulbul:v4-flash`. |
| Use the realtime Saaras socket with `endpointing=manual`. | Silero VAD stays the single authority on turn boundaries. Two VADs disagreeing cuts people off mid-sentence. |
| Default the voice LLM to `sarvam-105b-conversations`. | It never emits reasoning tokens, so the first word is fast. `sarvam-105b` is supported and used for post-call extraction. |
| `VOICE_PROVIDER=sarvam` by default, `gemini_live` as the fallback. | If Sarvam is selected without a key and Gemini is configured, startup logs the fallback clearly. |
| One consolidated SQL schema. | Easier for a new user than replaying dozens of historical migrations. |
| No SMS, chat-app, or payment code. | Out of scope for this track. A caregiver confirms the parent agreed to be called. `check_subscription` is a stub that always allows. |

## Hardening carried over

1. `AGENT_ID` startup guard, driven by `EXPECTED_AGENT_ID` instead of hardcoded IDs.
2. Ghost-session abort: if the parent's context cannot be loaded, hang up instead of talking with default names.
3. Unsolicited inbound calls (no `parent_id`) are rejected.
4. Cross-environment webhook guard: `23503` and `PGRST116` return `200`, so queues stop retrying.
5. Signaling reconnect backoff from 5 s, doubling to a 60 s cap.
6. Silero VAD with `stop_secs=0.7`.
7. `services/communications_guard.py`: a global stop switch that fails closed when live credentials exist.
8. Piopiy webhook authentication, compared in constant time, with a payload size limit.
9. Terminal hangup fallback, so a crashed pipeline never leaves a phone line open.

## Milestones

### M1.1: Sanitized core port and CI
- Backend: config, database, auth, parents, calls, cron, user routers, guards, metrics, memory.
- Frontend: landing, login, dashboard. Billing, admin, analytics, and private branding removed before the first commit.
- `scripts/public_safety_scan.py`: fails on key-shaped strings, `.env` files, cloud URLs, real-looking
  phone numbers, personal email addresses, and a private denylist. The denylist comes from an untracked file or a CI secret, so the terms never appear here.
- CI: safety scan, mocked backend `pytest`, frontend lint, tests, and build, as parallel jobs.
- **Done when:** all CI jobs pass with no real credentials.

### M1.2: Three Sarvam products in `backend/app/voice/sarvam_bot.py`
- Saaras `saaras:v4` for speech to text, Sarvam 105B through `https://api.sarvam.ai/v2/chat/completions`
  with the `api-subscription-key` header, Bulbul `bulbul:v4-flash` for speech.
- Tools: record a check-in answer, schedule a callback, end the call.
- **Done when:** mocked tests prove the cascade order, exact wire messages, provider fallback, and startup guards.
- Then: code review, recorded in `docs/REVIEW.md`.

### M2.1: Scheduling and retry loop
- Verify due-call selection, the 7 AM to midnight calling window, duplicate-call blocking, and the five-attempt retry chain.
- `SCHEDULER_BACKEND=local`: an in-process scheduler for the minute tick, retries, callbacks, and ring
  timeouts, so scheduled calls work without Google Cloud Tasks.
- **Done when:** tests cover a scheduled call, a no-answer retry, and a callback in local mode.

### M2.2: Frontend cleanup
- Align Add Parent, Schedule Call, and Call History with "Call Family More".
- **Done when:** the CI build and tests pass and the scan is clean.
- Then: second code review, appended to `docs/REVIEW.md`.

## Review rule

> Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores
> multiplied are below 5, just file it as an issue and leave the code alone.

## Known limits

- No live phone call is made in CI. Sarvam and Piopiy behaviour is tested against mocked sockets built
  from the published API reference. A live call needs the maintainer's keys and a consenting recipient.
- The local scheduler keeps timers in memory. After a restart, a sweep recovers calls that were left
  pending, but retries that were waiting in memory are lost until the next scheduled call.
