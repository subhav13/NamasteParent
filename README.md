# NamasteParent

**A voice companion that phones your parents in their own language, so you know when to call home and what to ask.**

Built for the Sarvam Year-End Hackathon, Resolution 06: *Call Family More*. It works in **10 Indian languages**
and uses **4 Sarvam AI products** (Saaras, Sarvam 105B, Bulbul and Mayura / Sarvam Translate), with Piopiy for
the phone line.

Your parent needs no app and no smartphone. They pick up an ordinary phone call and chat for a few minutes in
their own language, mixed with English as they normally would. You get a short note in the language you read:
how they sounded, whether they ate and slept, and anything worth asking about. The point is to prompt your own
call, not to replace it.

## 10 Indian languages

| Language | Code | Call voice (Bulbul) | Wording checked by a fluent speaker |
| --- | --- | --- | --- |
| Hindi · हिन्दी | `hi-IN` | `ishita_enhi_companion` | Not yet |
| Bengali · বাংলা | `bn-IN` | `roopa_bn_conversational` | Not yet |
| Tamil · தமிழ் | `ta-IN` | `nila_ta_customer` | Not yet |
| Telugu · తెలుగు | `te-IN` | `sravani_te_companion` | Not yet |
| Marathi · मराठी | `mr-IN` | `ishita_mr_conversational` | Not yet |
| Gujarati · ગુજરાતી | `gu-IN` | `pooja_gu_conversational` | Not yet |
| Kannada · ಕನ್ನಡ | `kn-IN` | `chaitra_kn_conversation` | Not yet |
| Malayalam · മലയാളം | `ml-IN` | `anagha_ml_companion` | Not yet |
| Punjabi · ਪੰਜਾਬੀ | `pa-IN` | `roopa_hi_companion` | Not yet |
| Odia · ଓଡ଼ିଆ | `od-IN` | `rashmita_or_companion` | Not yet |

Each parent has a language: it sets what the call listens for, what it speaks and in which voice, and the words
of the greeting. The family reads in any of the ten or in English. The greetings and voices were drafted without
a fluent speaker; please tell us where they are wrong. The codes and voices are checked against Sarvam's
published lists.

## 4 Sarvam AI products

| Sarvam product | Model | Code | What it does here |
| --- | --- | --- | --- |
| **Saaras**, speech to text | `saaras:v4` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py) | Hears the parent, in their language mixed with English |
| **Sarvam 105B**, language model | `sarvam-105b-conversations`, `sarvam-105b` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py), [`llm_json.py`](backend/app/services/llm_json.py) | Holds the conversation and records answers; writes the check-in note and memory |
| **Bulbul**, text to speech | `bulbul:v4-flash` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py) | Speaks to the parent, with a voice for each language |
| **Mayura / Sarvam Translate**, translation | `mayura:v1`, or `sarvam-translate:v1` | [`sarvam_translate.py`](backend/app/services/sarvam_translate.py) | Turns check-in notes into your language, and what you want to say into theirs |

## How it works

```
Next.js dashboard ──> FastAPI ──> SQLite file, or Cloudflare D1
  (static files)         │
                         │
     minute scheduler ───┤  who is due now? retry? call back?
                         ▼
                  Piopiy places the phone call
                         │
 parent's voice ─> Silero VAD ─> Saaras v4 ─> Sarvam 105B ─> Bulbul v4 Flash ─> parent hears a reply
                         │
                         ▼
        transcript ─> Sarvam 105B (JSON) ─> check-in note in English, trends, memory for the next call
                                                 │
                                                 └─> Mayura / Sarvam Translate ─> the note in your language
```

[`sarvam_bot.py`](backend/app/voice/sarvam_bot.py) wires Saaras, Sarvam 105B and Bulbul into one phone call. Set
`VOICE_PROVIDER=gemini_live` to use Gemini Live instead. If only one provider has a key, that one is used.

**On the dashboard**

- The latest check-in suggests a few things to ask, next to a button that dials your parent from your phone.
- **Say it in their language:** type what you want to ask and read it back in theirs. It needs only a Sarvam
  key, so you can try it before setting up any phone line.
- Check-in summaries and worries appear in your reading language (Settings), marked as machine translated, with
  the English one click away. Any call can be read in another language.
- Pick a daily time, pause for a trip, or ask the companion to check in right now.

**What it handles**

- Unanswered calls are retried up to five attempts, 12 minutes apart. If a call they answered breaks down on
  our side, they are rung only once more.
- Calls, including **Check in now**, are only placed between 7 AM and midnight in the parent's time zone.
- "I'm busy, call me in half an hour" becomes a real call back.
- Voicemail and network announcements (in Hindi and English) are recognised and hung up on.
- It introduces itself as an AI, gives no medical advice, and points to 112 in an emergency.
- One switch (`GLOBAL_COMMUNICATIONS_STOP`) stops all outgoing calls.

## Run it

You need Python 3.12 and Node 20.19 or later. No account or cloud service is needed to run the app. Phone
calls also need a [Sarvam](https://dashboard.sarvam.ai) API key and a [Piopiy](https://www.piopiy.com) voice
agent and number.

**1. Settings.**

```bash
cp .env.example .env
```

Fill in `JWT_SECRET` and `CRON_SECRET`, each with its own long random string (`openssl rand -hex 32` makes one).

**2. Backend.**

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m nltk.downloader punkt_tab   # sentence splitting for speech
uvicorn main:app --port 8001
```

The database is a file, `data/namasteparent.db`, created on first start.

**3. Dashboard**, in a second terminal.

```bash
cd frontend
cp .env.example .env.local    # the API's address
npm ci
npm run dev                   # http://localhost:3000
```

Create an account on the sign-in page, add a parent and set a call time. No calls are placed yet.

**4. Phone calls.** In `.env`, set `SARVAM_API_KEY`, `AGENT_ID`, `AGENT_TOKEN`, `PIOPIY_API_TOKEN` and
`PIOPIY_CALLER_ID`, then `VOICE_AGENT_ENABLED=true`. Restart the backend and check that
`http://localhost:8001/health` shows `"voice_agent_connected": true`. Press **Check in now**, or wait for the
scheduled time. Only add people who have agreed to be called.

A parent with no language chosen is called in `SARVAM_LANGUAGE` (default `hi-IN`), and `SARVAM_TTS_VOICE` is
the voice for that language only. The other languages use the voices in the table above.

No public URL is needed: the voice agent connects out to Piopiy, and the default scheduler runs inside the
backend. If you do have one, point Piopiy's status webhook at `/api/calls/status-callback` with your
`PIOPIY_WEBHOOK_SECRET` in the `x-webhook-secret` header. That reports busy and failed calls sooner.

## Before you host it for others

**Every account can place phone calls that you pay for.** Sign-up is open while `APP_ENV=development`, so that a
fresh clone works at once. Before anyone else can reach your server:

- Set `APP_ENV=production`, which closes sign-up, or `ALLOW_REGISTRATION=false`. A tunnel or a port forward
  makes a development server public too.
- Create accounts yourself: `cd backend && python -m app.accounts someone@example.com`. The same command sets a
  new password and signs out the old sessions.
- Only numbers starting with `ALLOWED_PHONE_PREFIXES` (default `+91`) are called.
- Each account is limited to `MAX_DAILY_CALLS_PER_USER` calls (default 30) in any 24 hours.
- Each account may have `MAX_DAILY_TRANSLATED_CHARS_PER_USER` characters (default 20,000) translated on request
  per day (UTC). Translating each new check-in note for its family is not counted.

The limits reduce the damage from a misused account. They do not replace controlling who can sign up.

`APP_ENV=production` also requires `PIOPIY_WEBHOOK_SECRET`, and `EXPECTED_AGENT_ID` when calls are on; the
server says which is missing.

## Cloudflare

All three parts are optional and independent.

**Database on D1.** Create a database and an API token that has only the D1 edit permission:

```bash
npx wrangler d1 create namasteparent   # prints the database_id
```

In `.env` set `DB_BACKEND=d1`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_D1_DATABASE_ID` and
`CLOUDFLARE_API_TOKEN`, then create the tables with `cd backend && python -m app.migrate`. The backend reaches
D1 over its REST API, which Cloudflare rate limits per user: enough for one household, not for many.

**Upgrading.** With D1, run `python -m app.migrate` from the new code **before** you start the new version. It
adds the new tables and columns and keeps your data, and the previous version still works on the result. A local
SQLite file upgrades itself at startup.

**Dashboard on Pages.** The dashboard is a static export. The API's address is built into it:

```bash
cd frontend
NEXT_PUBLIC_API_URL=https://api.example.com npm run build     # writes out/
npx wrangler pages deploy out
```

Or connect the repository in the Cloudflare dashboard: root directory `frontend`, build command
`npm run build`, output directory `out`, and `NEXT_PUBLIC_API_URL` as a build variable. Then set the backend's
`CORS_ORIGINS` to the Pages address.

**Backend behind a Tunnel.** The backend keeps a live connection for calls, so it runs on your own machine or
server rather than on Pages. A [named tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/create-local-tunnel/)
gives it a stable HTTPS address, on a domain whose DNS is on Cloudflare:

```bash
cloudflared tunnel login
cloudflared tunnel create namasteparent
cloudflared tunnel route dns namasteparent api.example.com
cloudflared tunnel run --url http://localhost:8001 namasteparent
```

A quick tunnel (`cloudflared tunnel --url http://localhost:8001`) needs no domain, but its address changes on
every start, so the dashboard has to be rebuilt each time. Read "Before you host it for others" first.

## Scheduling

| `SCHEDULER_BACKEND` | Use it for |
| --- | --- |
| `local` (default) | Trying it out or a single server. No cloud account needed. Waiting retries and call backs are stored, so they resume after a restart. |
| `cloud_tasks` | Google Cloud Tasks for retries. Have a cron job POST to `/api/cron/trigger-daily-calls` every minute and `/api/cron/monthly-reset` every month, with `CRON_SECRET` in the `X-Cron-Secret` header. |

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && pytest -n auto
TEST_DB_BACKEND=d1 pytest -n auto     # the same tests through the D1 client, against a local stand-in
cd frontend && npm run lint && npm test && npm run build
python scripts/public_safety_scan.py
```

`python scripts/check_languages_live.py` tries the ten languages against the real Sarvam service with your own
key: it translates a sentence, speaks each greeting to an audio file and sends that back to Saaras. It costs a
few rupees and never dials anyone. All ten passed on 25 December 2026. That shows the service accepts the
languages and voices and understands its own speech, not that a parent would find a voice or a wording natural.

The tests need no keys. They run the real pipeline against local servers that imitate Sarvam's published API.
CI runs all of this on every pull request.

## Known limits

- CI never places a real phone call or contacts Sarvam or Piopiy, so test with your own keys first.
- No fluent speaker has checked the greetings, fixed lines or voices in any of the ten languages. Sarvam lists
  no female Punjabi voice, so Punjabi uses the Hindi companion voice Roopa.
- Translation is by machine and can be wrong, including names. The English note is one click away. In live tries
  English into the other languages mostly worked, though short worries were sometimes garbled. Out of an Indian
  language it was uneven, and sometimes came back as Hindi in Latin letters.
- The dashboard's own labels, suggested questions and status messages are in English.
- "Too short to count" goes by the number of words, which some languages need fewer of.
- With `VOICE_PROVIDER=gemini_live`, Punjabi and Odia calls use Hindi speech settings; the voice SDK lists only
  the other eight.
- In `local` mode, a retry or call back that falls more than three hours behind (because the backend was
  down) is dropped. The next day's call goes ahead.
- Run one backend process. The phone connection, the local scheduler and the sign-in lockout live inside it.
- If the database is unreachable when a call ends, the backend keeps the result in memory and tries for 10
  minutes. A restart or a longer outage loses it.
- The D1 code is tested against a local stand-in that enforces what Cloudflare documents, not against
  Cloudflare itself.
- There is no password reset by email. Whoever runs the server resets one with `python -m app.accounts`.
- Calls are not recorded. The code supports it only for a parent whose `allow_audio_recording` is set to
  `true` in the database, and there is no screen for that yet.
- The person adding a parent confirms their consent. The app does not verify it with the parent.
- This is not a medical or emergency service. It can mishear or miss things.

More detail is in the [plan and design decisions](docs/PLAN.md).

## License

[MIT](LICENSE)
