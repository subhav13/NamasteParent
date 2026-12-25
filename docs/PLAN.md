# NamasteParent: Day 1 and early Day 2 plan

**Track:** Resolution 06, "Call Family More".
**Goal:** a judge can clone this repo, add their own keys, and have a Hinglish voice agent call a
parent on schedule, retry when nobody answers, and show the family a short check-in report.

This repository is a fresh, sanitized port. It carries no git history from any earlier codebase.

## Architecture

```
Next.js dashboard ──JWT──> FastAPI ──> SQLite file, or Cloudflare D1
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

Until M2.3 lands, the code still uses Supabase for the database and sign-in.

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

### M2.3: Cloudflare D1, backend sign-in and Cloudflare Pages
**Goal:** no Supabase anywhere. A judge runs everything with no account at all. A host gets a free
database that never pauses.

**Status: planned, not started.** Facts about D1 below come from Cloudflare's documentation. The schema,
constraints, races and index choices were tried on SQLite 3.45, and the static export was built, both in
throwaway copies. Nothing has been run against a real D1 database yet.

#### What we give up, and what replaces it

| Supabase gave us | Replacement |
| --- | --- |
| Postgres | SQLite file by default; D1 with `DB_BACKEND=d1`. Same schema file, same SQL, same code path. |
| Row level security | Nothing reaches the database except the API, which already checks ownership on every route. That check becomes the only layer, so a new test fails if any route is reachable without a token. |
| Sign-up, sign-in, sessions | `/api/auth/*` below |
| Sign-in rate limits | Failed sign-ins limited per email address |
| "Turn off sign-ups" switch | `ALLOW_REGISTRATION`, off by default in production |
| Password reset by the host | `python -m app.accounts <email>` sets a password or creates an account |
| Email confirmation, Google sign-in | Dropped. An email address is only a login name. |

Existing Supabase accounts and data are not migrated.

#### Files

| | Backend | Frontend, tools and docs |
| --- | --- | --- |
| **Add** | `app/db/query.py` (query builder, value conversion, errors), `app/db/backends.py` (SQLite and D1), `app/migrate.py`, `app/accounts.py`, `app/routers/auth.py`, `app/services/auth_service.py`, `app/security/passwords.py`, `app/security/tokens.py`, `tests/sqlite_db.py`, `tests/d1_server.py`, `tests/test_database.py`, `tests/test_auth.py` | `src/lib/session.ts`, `src/lib/session.test.ts`, `public/_headers`; skill: `features/accounts-and-sign-in.md`, `features/database-backends.md` |
| **Rewrite** | `migrations/001_schema.sql` (SQLite dialect), `app/database.py` | `src/app/login/page.tsx`, `src/lib/useRequireSession.ts` |
| **Change** | `config.py`, `main.py`, `app/startup.py`, `app/dependencies.py`, `app/routers/user.py`, `app/schemas.py`, `app/services/{parent_service,communications_guard,call_manager,call_workers,memory_service}.py`, `requirements.txt`, `Dockerfile`, `tests/conftest.py`, `tests/voice/conftest.py`, and tests that name Supabase errors | `next.config.ts`, `src/lib/{api,apiClient}.ts`, `src/app/privacy/page.tsx`, `package.json` and lockfile, both `.env.example`, both READMEs, `.gitignore`, `ci.yml`, `scripts/public_safety_scan.py`, the verification skill |
| **Delete** | `tests/fake_supabase.py` | `src/lib/supabase.ts`, `src/lib/signInOptions.ts` and its test |

Dependencies: remove `supabase` (and with it `postgrest`) and `@supabase/supabase-js`. Add `PyJWT`, which
today arrives only through other packages. Everything else uses the standard library and `httpx`, already here.

#### Database layer

Call sites keep today's chained form, `table("call_logs").update(...).eq(...).in_(...)`. Most of the 35 outside
`database.py` stay exactly as they are, so the guards inside them are not rewritten. The builder supports only what the code uses.

- **Parameters:** every value is bound. Table and column names are checked against a fixed list, so nothing
  from a request can become SQL text.
- **Strings only:** D1's REST API documents bound parameters as strings. So both backends bind strings, write
  `NULL` as a keyword and `LIMIT` as a checked integer, and let typed columns convert. Local SQLite therefore
  sees exactly what D1 sees.
- **Lists:** `in_()` binds one JSON array through `json_each(?)`. D1 allows 100 parameters per query, and one
  busy minute could pass that.
- **Reading back:** flags become `bool` and JSON columns become objects, by column name. This matters for
  consent: recording is allowed only when `allow_audio_recording is True`, and SQLite returns `1`.
- **Times:** stored as fixed-width UTC text with six decimals. The builder converts on write *and* in filters,
  because call times arrive with a `+05:30` offset and would sort wrongly as text.
- **Three embedded selects** become plain joins: the parent with the owner's *name only*, and the family list with
  its memory and latest call. No query can return an email or password hash with a parent.
- **SQLite:** `data/namasteparent.db` (gitignored, mode 600), a new connection per operation, foreign keys on, WAL,
  5 second busy timeout. The schema is applied at startup.
- **D1:** `POST /accounts/{id}/d1/database/{id}/query` over one `httpx` client, 15 second timeout. Apply the
  schema with `python -m app.migrate`; a running server never changes a shared database.
- **Startup check:** selects the newest columns and names the command to run if they are missing (closes #16).

Every table is `STRICT`, as Cloudflare recommends. Where each rule goes:

| Rule today | In SQLite and D1 |
| --- | --- |
| One active parent per phone number | Partial unique index, unchanged |
| At most 4 active parents per user, safe under races | `BEFORE INSERT` trigger with `RAISE(ABORT, ...)`. Writes are serialised, so no row lock is needed. Tried with 12 simultaneous inserts: 4 accepted. |
| Memory row for every parent | `AFTER INSERT` trigger |
| Allowance never below 0; valid call status; single stop-switch row | `CHECK` constraints, unchanged |
| Valid booleans, timestamps, JSON | New `CHECK`s. A timestamp that would sort wrongly cannot be stored. |
| One metrics row per parent and day | `UNIQUE (parent_id, date)` with `ON CONFLICT DO UPDATE` |
| Only one caller wins a status change or allowance spend | Same single `UPDATE ... WHERE <expected state> RETURNING *`. Tried with 16 simultaneous claims: 1 winner. |
| Call count function | One `UPDATE ... SET call_count = call_count + 1`, still never retried |
| Redelivered retry cannot dial twice | Same fixed log id per failed call; the duplicate key is refused |
| Deleting a user removes their data | `ON DELETE CASCADE`, unchanged |
| Indexes | `(status, created_at)`, and `(status, next_retry_at)` where a retry is waiting. With the current pair SQLite would read every failed call ever made, each minute, and D1 bills rows read. |

**Retry-loop guard.** `DatabaseError.code` keeps the standard codes `23503`, `23505` and `23514`, mapped from
SQLite's messages in both backends, so the callers' checks do not change. A webhook or task for a parent that is
not in this database still gets `200`. `PGRST116` goes, because only Supabase produced it: a missing row is already
a `ValueError`, handled the same way. `DatabaseError` carries no `status_code`, because the callers treat a
4xx there as "drop this call", and a wrong Cloudflare token must not do that.

**Lost responses.** Cloudflare says a write may be applied even when the caller sees a timeout or 5xx. That is the
case `with_retries`, `_claim` and the fixed log ids already handle, and their tests stay.

**Stop switch.** Still read fresh before every call and still blocks when it cannot be read. D1 answers from its
primary copy unless a session API we do not use is involved.

#### Sign-in

| Endpoint | Behaviour |
| --- | --- |
| `POST /api/auth/register` | 201 with a token. 409 if the email is taken, 403 if registration is closed. User and credentials are saved in one transaction. |
| `POST /api/auth/login` | 200 with a token. The same 401 for a wrong password and an unknown email, and the same work done for both. 429 after 10 failures in 15 minutes for one email. |
| `GET /api/auth/me` | The signed-in user's id, email and name |

- **Passwords:** 8 to 128 characters. `hashlib.scrypt` with N=2^14, r=8, p=5 (an OWASP setting: 16 MB, about 0.25 s
  here), a 16-byte salt, compared in constant time. The settings are stored with each hash, so they can be raised later.
  At most two hashes run at once, off the event loop: a burst of sign-ins must not disturb a live phone call.
- **Storage:** a separate `user_credentials` table, so no `SELECT *` on users can return a hash.
- **Tokens:** HS256 through PyJWT with the algorithm pinned, and `sub`, `iat`, `exp`, `iss` and `ver` required. Valid
  for 7 days, with no refresh token. `ver` must match the stored version, so setting a new password signs out every device.
- **`JWT_SECRET`:** required, at least 32 characters, different from `CRON_SECRET`. The startup error names the
  setting and never shows its value.
- **Unchanged rule:** a bad token is 401, an unreachable database is 503. The dashboard signs out on 401, so an outage
  must not look like one. A user who no longer exists is 401.
- **Deleting an account** becomes one `DELETE` that cascades to parents, calls and notes. That is what deleting the
  Supabase user did, but it can no longer half-finish (closes #12). The privacy page is corrected to match.

**Tests** sign in with a real token from the real code instead of overriding the dependency. `FakeSupabase` is replaced
by a fresh SQLite file per test, copied from a migrated template. Its helper keeps `add`, `row`, `rows`, `fail` and
`lose_response`, and rows read through to the file, so most of the 295 tests stay as they are and now meet real constraints.

#### Dashboard on Cloudflare Pages

- `output: "export"` in `next.config.ts`. All five pages are already static; a trial build wrote `out/` with no route changes.
- `session.ts` keeps the token in `localStorage`, as Supabase's client did, and signs out other tabs.
- A wrong password also returns 401, which today means "sign out and reload". The sign-in requests skip that rule, or
  the error message would vanish.
- `public/_headers` forbids framing and sets `nosniff` and a referrer policy. Google sign-in and `npm start` are removed.
- Deploy: root `frontend`, command `npm run build`, output `out`, or `npx wrangler pages deploy out`. The API address
  is fixed at build time and must be HTTPS. Add the Pages address to `CORS_ORIGINS`.

#### Settings

| File | Remove | Add |
| --- | --- | --- |
| `.env.example`, `.env` | `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY` | `JWT_SECRET`, `ALLOW_REGISTRATION`, `DB_BACKEND=sqlite`, `SQLITE_PATH`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_D1_DATABASE_ID`, `CLOUDFLARE_API_TOKEN` |
| `frontend/.env.example`, `.env.local` | both Supabase values, `NEXT_PUBLIC_ENABLE_GOOGLE_SIGN_IN` | nothing; only `NEXT_PUBLIC_API_URL` is left |

- The local `.env` files are edited by a script that prints key names only. It generates `JWT_SECRET` and leaves the
  Cloudflare values blank. The token needs only D1 edit permission.
- `DB_BACKEND=d1` without all three Cloudflare values stops startup and names what is missing.
- The Docker image also copies `migrations/` and gets a writable `/data`. CI starts it and applies the schema offline.
- `.gitignore` adds `data/` and database files. The safety scan adds a database-file rule and Cloudflare's `cfut_` and
  `cfat_` token formats, and keeps its Supabase rules to catch old keys.

#### Verification skill

The harness runs the real app on a real SQLite file in the run's proof folder, with real registration and sign-in.
`FakeSupabase` and the fake sign-in endpoints go. Only Piopiy, the phone line and Sarvam's servers stay imitated. The
`ui-*` legs drive the exported `out/` site through a small server that follows Pages' documented routing, so they test what is deployed.

All 13 current legs stay. New ones:

| Leg | Proves |
| --- | --- |
| `api-sign-in` | Register, sign in, `me`; duplicate email; wrong password and unknown email look the same; expired, altered and unsigned (`alg: none`) tokens refused; lockout after 10 failures; the password is nowhere in the database file |
| `api-user-isolation` | A second real user cannot read, change, call or delete the first user's parent, calls or recordings |
| `api-database-rules` | Duplicate phone, fifth parent, memory row, and account deletion leaving no rows |
| `api-one-winner` | Simultaneous no-answer reports for one call start one retry |
| `api-restart-keeps-retry` | The backend is stopped and started: the waiting retry still rings once and the token still works. An in-memory database could never show this. |
| `api-database-outage` | 503 rather than 401, and no call is placed while the stop switch cannot be read |
| `ui-register-and-sign-in` | The same through the page, including a wrong password that keeps its message, and sign-out |

- **D1:** every `api-*` leg runs a second time with `DB_BACKEND=d1` against a local server that speaks D1's
  documented HTTP format over SQLite. CI runs the backend suite both ways too.
- **Real D1 (opt-in):** `verify.py run --live-d1` repeats those legs on Cloudflare. It takes its own `VERIFY_D1_*`
  values, never `.env`, and refuses a database that is not empty or whose name does not end in `-verify`. It also records latency.
- **Seen to fail:** each new guardrail leg is run once against a deliberately broken copy, and the result is kept.
- **Restore** deletes every synthetic row, checks that only the stop-switch row is left, then deletes the file.

#### Order of work
Four commits, each passing tests and the safety scan, pushed together: database layer; sign-in and removal of
`supabase`; dashboard; verification skill, CI and docs.

**Done when**
- `git grep -il supabase` finds only the safety scan, `docs/REVIEW.md` and this plan, and a clean install has no Supabase package.
- A fresh clone with two generated secrets and no accounts can register, add a parent and set a call time.
- The backend suite passes on SQLite and on the D1 stand-in. Frontend checks, the export, the scan and CI pass.
- `verify.py run` passes on the clean commit. The live D1 run passes, or is reported as not done.
- Then: a third code review, since sign-in is now our own code.

#### Decisions for the maintainer
Work can start on the defaults.

1. **Where will the backend run?** Pages hosts only the dashboard. The backend holds the phone connection and the
   scheduler, so it needs a computer that stays on, and "free" depends on that computer. *Default: your own machine, with
   Cloudflare Tunnel for HTTPS.* A quick tunnel gets a new address each start, which means rebuilding the dashboard.
2. **Is D1's REST limit acceptable?** Cloudflare calls this API "best suited for administrative use". It allows 1,200
   requests per 5 minutes across the whole Cloudflare user, then blocks for 5 minutes. Counted on the current
   code, an idle backend uses 25 per 5 minutes, a call adds 26 in all, and each dashboard watching a live call uses 180. *Default: yes for one
   household or a demo, with SQLite for judging.* A block stops new calls safely, but a call ending during one can lose
   its notes (#14) or its retry (#18), so both should be scored again for D1. For more users, a small Worker in front of D1 removes the limit.

## Review rule

> Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores
> multiplied are below 5, just file it as an issue and leave the code alone.

## Known limits

- No live phone call is made in CI. Sarvam and Piopiy behaviour is tested against mocked sockets built
  from the published API reference. A live call needs the maintainer's keys and a consenting recipient.
- The local scheduler keeps timers in memory. Waiting retries and call backs are also stored on their
  call records and resume after a restart. One more than three hours overdue is dropped.
