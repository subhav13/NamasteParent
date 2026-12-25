# NamasteParent

**A Hinglish voice companion that phones your parents on schedule, so you know when to call home and what to ask.**

Built for the Sarvam Year-End Hackathon, Resolution 06: *Call Family More*. It uses three Sarvam models
(Saaras, Sarvam 105B and Bulbul) for the conversation and Piopiy for the phone line.

Your parent needs no app and no smartphone. They pick up an ordinary phone call, chat for a few minutes in
Hindi or Hinglish, and you get a short note: how they sounded, whether they ate and
slept, and anything worth asking about. The point is to prompt your own call, not to replace it.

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
        transcript ─> Sarvam 105B (JSON) ─> check-in note, trends, memory for the next call
```

| Sarvam product | Model | Where |
| --- | --- | --- |
| Saaras, speech to text | `saaras:v4` | `SaarasRealtimeSTTService` in [`sarvam_services.py`](backend/app/voice/sarvam_services.py) |
| Sarvam 105B, conversation and tools | `sarvam-105b-conversations` | `SarvamLLMService` in the same file |
| Sarvam 105B, check-in notes and memory | `sarvam-105b` | [`llm_json.py`](backend/app/services/llm_json.py) |
| Bulbul, text to speech | `bulbul:v4-flash` | `BulbulTTSService` in `sarvam_services.py` |

[`sarvam_bot.py`](backend/app/voice/sarvam_bot.py) wires the three into one phone call. Set
`VOICE_PROVIDER=gemini_live` to use Gemini Live instead. If only one provider has a key, that one is used.

**On the dashboard**

- The latest check-in suggests a few things to ask, next to a button that dials your parent from your phone.
- Pick a daily time, pause for a trip, or ask the companion to check in right now.

**What it handles**

- Unanswered calls are retried up to five attempts, 12 minutes apart. If a call they answered breaks down on
  our side, they are rung only once more.
- Calls, including **Check in now**, are only placed between 7 AM and midnight in the parent's time zone.
- "I'm busy, call me in half an hour" becomes a real call back.
- Voicemail and network announcements are recognised and hung up on.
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
`CLOUDFLARE_API_TOKEN`, then create the tables with `cd backend && python -m app.migrate`. The command creates
what is missing; it does not add columns to tables that already exist. The backend reaches D1 over its REST
API, which Cloudflare rate limits per user: enough for one household, not for many.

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

The tests need no keys. They run the real pipeline against local servers that imitate Sarvam's published API.
CI runs all of this on every pull request.

## Known limits

- CI never places a real phone call or contacts Sarvam or Piopiy, so test with your own keys first.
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
