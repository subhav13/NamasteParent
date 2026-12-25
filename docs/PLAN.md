# NamasteParent: implementation plan

**Track:** Resolution 06, "Call Family More".
**Goal:** a judge can clone this repo, add their own keys, and have a Hinglish voice agent call a
parent on schedule, retry when nobody answers, and show the family a short check-in report.

This repository is a fresh, sanitized port. It carries no git history from any earlier codebase.

## M2.4: Ten Indian languages and Sarvam Translate

**Status: planned, nothing built.** Branch `feat/m2.4-multilang-translate`, PR #34. Older milestones follow below.

**Goal:** a parent is called in their own language, the family reads the check-in in theirs, and a judge can
try translation in all ten languages without placing a call.

**Why now:** the [hackathon page](https://sarvam.ai/year-end-hackathon) gives 2 points for each Indian language "that
works in your app", up to 10, and 5 for a fourth product "a feature in your code really uses". Submissions close on 30 December.

### What Sarvam's documentation says

Checked on 25 December 2026. Nothing here has been tried with a real key.

| Fact | What it means for us |
| --- | --- |
| [Odia is `or-IN` on realtime speech to text and `od-IN` on the other products we use](https://docs.sarvam.ai/api/getting-started/supported-languages); the wrong one is rejected. | We store `od-IN` and convert it only for Saaras. Passing one code to every product would end every Odia call at once. |
| Saaras `codemix` writes English words in Latin script and Indian words in their own script. | It stays the mode for all ten languages. |
| [Bulbul v4 Flash](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/how-to/set-the-language) accepts any voice with any of the ten, and sounds most natural with one built for the language. | One voice per language, below. |
| Sarvam 105B takes no language setting. It answers in the language of the prompt. | The prompt names the language and its script. |
| [`POST /translate`](https://docs.sarvam.ai/api-reference/text/translate-text) with `mayura:v1`: these ten plus English, at most 1,000 characters, casual or formal tone. `sarvam-translate:v1`: 2,000 characters, formal only. | `mayura:v1` with `mode: modern-colloquial` for family notes. `SARVAM_TRANSLATE_MODEL` can select the other, which is sent `formal`. |
| ₹2 per 1,000 characters, 60 requests a minute on the basic plan. | Translate on request, save the result, and limit each account. |

### Languages and voices

`backend/app/languages.py` is the only list in the backend. `frontend/src/lib/languages.ts` repeats code and label, and a
test compares the two.

| Code | Label in the picker | Respectful "you" | Bulbul v4 Flash voice | Female? |
| --- | --- | --- | --- | --- |
| `hi-IN` | हिन्दी (Hindi) | आप | `ishita_enhi_companion` (as today) | yes |
| `bn-IN` | বাংলা (Bengali) | আপনি | `roopa_bn_conversational` | yes |
| `ta-IN` | தமிழ் (Tamil) | நீங்கள் | `nila_ta_customer` | by name only |
| `te-IN` | తెలుగు (Telugu) | మీరు | `sravani_te_companion` | by name only |
| `mr-IN` | मराठी (Marathi) | तुम्ही | `ishita_mr_conversational` | yes |
| `gu-IN` | ગુજરાતી (Gujarati) | તમે | `pooja_gu_conversational` | yes |
| `kn-IN` | ಕನ್ನಡ (Kannada) | ನೀವು | `chaitra_kn_conversation` | by name only |
| `ml-IN` | മലയാളം (Malayalam) | നിങ്ങൾ | `anagha_ml_companion` | by name only |
| `pa-IN` | ਪੰਜਾਬੀ (Punjabi) | ਤੁਸੀਂ | `roopa_hi_companion` | yes |
| `od-IN` | ଓଡ଼ିଆ (Odia) | ଆପଣ | `rashmita_or_companion` | by name only |

- Every ID is in Sarvam's published list. "Yes" means Sarvam lists that speaker as female; the rest must be heard first.
- **Punjabi** has three speakers of its own, and Sarvam labels none of them female. The companion speaks as a woman, and Sarvam
  recommended Roopa for Punjabi on Bulbul v3, so we use Roopa's companion voice. `harpreet_pa_narration` is the one to compare.
- `SARVAM_LANGUAGE` stays the default for a parent with no language, and `SARVAM_TTS_VOICE` now sets the voice of that
  language only. An `.env` copied from `.env.example` names a Hindi voice, which would otherwise be used for all ten.
- English is offered for reading, not for calls.
- On the Gemini Live fallback, the voice SDK lists eight of the ten. Punjabi and Odia keep `hi-IN` speech settings there
  and the prompt names the language. Not tried with a real key.

### How it behaves

**The call.** Each parent has a language. It selects the Saaras code, the Bulbul code and voice, the language and script in
the prompt, and the fixed spoken lines: greeting, recording notice, "your child", and the two apology lines. Hindi keeps
today's wording. Verbs for the companion herself are feminine where the language marks it (Hindi, Marathi, Gujarati, Punjabi).

**The note.** Sarvam 105B writes every field in English, whatever language was spoken, and so do the live answers and the
memory note. Scores, the mood emoji and the "chest", "fall" and "breathing" warnings look for English words, so a worry noted in
Tamil would not be flagged.

**Reading it.** Each family member picks a reading language in Settings; unset means English. After a call is saved, the
summary and worries are translated into it and stored. Medicine names stay visible in the original facts underneath, the English is
one click away, and the text is marked as machine translated.

**Talking back.** A "Say it in their language" card on the dashboard turns what the family wants to ask into the parent's
language, for their own call. It works with no parent and no calls, so it is also the judge's test page.

### Storage

- `parents.language` and `users.reading_language`: new `TEXT` columns that may be empty. The API always returns a real code.
- `call_translations`: call, language, summary, worries, time; one row per call and language, deleted with the call.
- **Existing databases** need a real upgrade: `CREATE TABLE IF NOT EXISTS` skips a table that exists (#16). `apply_schema` will
  read `PRAGMA table_info` and run `ALTER TABLE ... ADD COLUMN` for what is missing. A SQLite file is upgraded at
  startup; D1 with `python -m app.migrate`, **before** the new version starts. The old version still works on the new schema.

### API

All need a sign-in. Languages are checked against the list, and anything else is 422.

| Endpoint | Behaviour |
| --- | --- |
| `POST`, `PUT /api/parents` | Accept `language`. Changing it is not a schedule change and uses none of the weekly allowance. |
| `GET`, `PATCH /api/user/profile` | Include `reading_language` |
| `POST /api/translate` | `text` (1 to 1,000 characters), `source_language`, `target_language`: returns `translated_text`. Stores nothing. |
| `POST /api/parents/{id}/logs/{log_id}/translation` | `language`: returns the saved translation, or makes and saves it. Same ownership rule as recordings; 404 without a summary. |
| `GET /api/parents`, `GET .../logs` | Each call includes its saved translation in the reader's language, if there is one |

`backend/app/services/sarvam_translate.py` makes the request with `httpx` and the `api-subscription-key` header.

| Problem | Answer |
| --- | --- |
| No `SARVAM_API_KEY` | 503, "Translation is not set up on this server." Nothing is sent. |
| Timeout (10 s), no connection, 429, 5xx, empty or unreadable answer | 503, "Translation is busy. Please try again in a minute." No automatic retry. |
| 400, 402, 403, 422 from Sarvam | 503, "Translation is not available right now." The status is logged, never the text. |
| Over `MAX_DAILY_TRANSLATED_CHARS_PER_USER` (default 20,000, about ₹40) | 429. Saved translations stay free, and translation after a call is not counted. |
| Same source and target | The text comes back unchanged. Nothing is sent. |

Sarvam's 403 is never passed on, and nothing here returns 401, which signs the dashboard out. A failed translation after a call
changes nothing else: the call is already saved, and the English note is shown with a button to try again.

### Problems found while planning

Scored with the review rule at the end of this file.

| Problem | Often × bad | Action |
| --- | --- | --- |
| Existing databases do not gain new columns, so adding a parent fails | 10 × 8 | Commit 1 |
| Odia sent to Saaras as `od-IN` | 10 × 8 on Odia calls | Commit 2 |
| Worries written in another language miss the warning words | 5 × 7 | Commit 3 |
| The voice in an existing `.env` replaces all ten | 9 × 3 | Commit 2 |
| **Affects Hindi today:** the voice SDK does not see `।` as the end of a sentence. In Hindi, Bengali, Punjabi and Odia, speech starts only when the whole reply is written. The other six are fine. Seen by running the SDK's own splitter; the delay is not measured. | 9 × 1 | Commit 2 |
| "Do not record" is recognised only in Hindi and English. The model also checks, and recording is off by default. | 1 × 7 | Commit 2 |
| Network announcements are recognised only in Hindi and English | 2 × 2 | Filed as #32 |
| "Too short" counts words, and some languages say much in one or two | 1 × 3 | Filed as #33 |

### Commits

Each passes the backend tests on SQLite and the D1 stand-in, the frontend checks and the safety scan, and leaves the app working.

1. **`feat: store a language for each parent and reader`**: `languages.py`, schema, upgrade step, column lists, startup check, parent and
   profile API.
   *Check:* a database made from the M2.3 schema gains the columns, keeps its rows, and matches a new one; running it twice is harmless;
   an unknown code is 422; an empty language follows `SARVAM_LANGUAGE`.
2. **`feat: speak the parent's language on calls`**: prompt, fixed lines, `sarvam_bot.py`, `sarvam_services.py`, the Gemini fallback's language,
   sentence ends, "do not record" phrases.
   *Check:* one full pipeline test per language against a stand-in that refuses any code or voice missing from a saved copy of
   Sarvam's list. Odia goes out as `or-IN` to Saaras and `od-IN` to Bulbul. Fixed lines are in the right script, with the name filled in. The first
   sentence is spoken before the reply ends in all ten. Hindi wording is unchanged.
3. **`feat: write check-in notes in English`**: prompts in `summarize.py` and `memory_service.py`, and the tool descriptions.
   *Check:* the requests name the call's language and ask for English; existing score tests pass unchanged.
4. **`feat: add Sarvam Translate`**: `sarvam_translate.py`, its router, settings, daily limit.
   *Check:* exact request for both models; every row of the problem table; no text or key in the logs; no request for the same language.
5. **`feat: translate check-in notes for the family`**: `call_translations`, the step after a call, the call endpoint, call lists.
   *Check:* a second read sends nothing; another user gets 403; a failed translation leaves the call completed; deleting the account
   removes the rows.
6. **`feat: choose languages on the dashboard`**: picker in the parent form, label on the parent, reading language in Settings.
   *Check:* unit tests for labels, payload and "only what changed"; the list matches the backend's.
7. **`feat: translate on the dashboard`**: the "Say it in their language" card, translated notes with "Show original", "Read in…" on a call.
   *Check:* unit tests for the states (loading, failed, not set up); translated text carries its `lang`; works by keyboard and on a phone.
8. **`docs: ten languages and four Sarvam products`**: README, privacy page, landing page, `.env.example`.
   *Check:* the README opens with "10 Indian languages" and "4 Sarvam AI products", with a table of each: all ten names and codes, and Saaras,
   Sarvam 105B, Bulbul and **Mayura / Sarvam Translate** with model, file and feature. The D1 upgrade order is explained.
9. **`test: verify languages and translation`**: new feature page and legs in the verification skill, and the live check below.
   *Check:* a full `verify.py run` and `negative_controls.py`. This also covers the run still owed for the last two M2.3 fixes.

| New leg | Proves |
| --- | --- |
| `voice-ten-languages` | A call in each language, with the right codes, voice and script |
| `api-older-database-upgrade` | An M2.3 database starts, keeps its data and accepts a language |
| `api-languages` | Set, change and refuse a language; reading language; ownership |
| `api-translate` | Real app, stand-in Sarvam: success, saved result, daily limit, no key, outage, no sign-in |
| `ui-languages-and-translate` | Add a Tamil-speaking parent, translate a sentence, read a note in Bengali, see a clear message when it fails |

Negative controls, each of which must make its leg fail: Odia sent unconverted; no upgrade step; no ownership check on a call's
translation; no daily limit.

**Live check (opt-in):** `python scripts/check_languages_live.py` uses the maintainer's own key. For each language it translates one sentence,
speaks the greeting to an audio file outside Git, sends that audio to Saaras and prints what it heard. It costs a few rupees, never dials
anyone and never runs in CI. If it is not run, the README says so.

If time runs short, commits 1, 2, 4, 6, 7 (the card alone) and 8 carry both goals. Do not cut 3 while 2 is in.

### Done when

- A parent can be saved, shown and called in each of the ten languages, proved leg by leg against the stand-in.
- A judge with only a Sarvam key can sign up and translate between any two of the ten on the dashboard. Without a key they see why not.
- An M2.3 database upgrades without losing a row, on SQLite and on the D1 stand-in.
- CI passes with no keys, the safety scan is clean, and `verify.py run` passes on the clean commit.
- The live check has been run, or is reported as not run.
- Then: a fourth code review, appended to `docs/REVIEW.md`.

### Decisions for the maintainer

Work can start on the defaults.

1. **Who checks the wording and voices?** The greeting tells a parent they are talking to an AI, so it must be right. *Default: ship the
   drafts, and have the README name the languages a fluent speaker has checked.* The voices can be heard on
   [Sarvam's page](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices) without a key.
2. **Translate the family's notes before the companion reads them?** *Default: no.* Sarvam 105B reads them as typed, and a mistranslated
   medicine name would be spoken to the parent.
3. **Is 20,000 characters a day per account right?** *Default: yes*, because anyone with an account spends the host's credit.

**Not in this milestone:** translating whole transcripts, a dashboard whose own labels are translated, and changing language during a call.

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

**Status: built.** The code is tested on SQLite and on a local stand-in for D1. Facts about D1 below come from
Cloudflare's documentation: nothing has been run against a real D1 database or a real Pages deployment yet.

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

The harness runs the real app on a real SQLite file in a temporary folder, with real registration and sign-in.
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
- **Restore** deletes every account, leaving only the harness's own and the stop-switch row. Cleanup removes the files.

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
   its notes (#14) or its retry (#18), so both should be scored again for D1. Review 3 did, and both are fixed. For more users, a small Worker in front of D1 removes the limit.

## Review rule

> Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores
> multiplied are below 5, just file it as an issue and leave the code alone.

## Known limits

- No live phone call is made in CI. Sarvam and Piopiy behaviour is tested against mocked sockets built
  from the published API reference. A live call needs the maintainer's keys and a consenting recipient.
- The local scheduler keeps timers in memory. Waiting retries and call backs are also stored on their
  call records and resume after a restart. One more than three hours overdue is dropped.
