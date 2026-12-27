# NamasteParent

**A voice companion that phones your parents in their own language, so you know when to call home and what to ask.**

Your parent needs no app and no smartphone. They pick up an ordinary phone call and chat for a few minutes in
their own language, mixed with English as they normally would. The point is your own call, not the companion's:

1. **The paper.** You photograph a prescription and check what was read. Two readers read it (the second is not
   yet tried live), and where they differ you choose. Only what you confirm reaches a call.
2. **The call.** At the time you pick, the companion rings and asks, by name, about the doses that have come round.
3. **The note.** You read how it went in your own language, with what was missed or worrying set apart, and
   under each worry the words your parent said, or that no line of theirs says it.
4. **What to call about.** One card gives the reasons, the day each came up, and a first thing to say, in their
   language.
5. **Your call.** You ring them yourself. The app counts your calls against a weekly goal, not its own.

<p>
  <img src="docs/images/card.png" alt="The demo's last step: Basanti forgot her Amlodipine. The first thing to say is Asha's own question in Odia, with a button to hear it, and your own calls are counted below" width="300">
  <img src="docs/images/moment.png" alt="The demo's first step after the call has played: Asha's question, Basanti's answer as Saaras wrote it, the pause, the reply with today's sentence check on it, and the missed dose in the note" width="300">
</p>

Built for the Sarvam Year-End Hackathon, Resolution 06: *Call Family More*. It works in **10 Indian languages**
and uses **10 of Sarvam's 11 products** (five of them not yet tried live), with Piopiy for the phone line.

## Try the demo

The landing page is the demo's first step. One tap plays 22 seconds of a recorded call: Asha asks Basanti about
a tablet by name, Basanti says she forgot it, and Asha says to ask the doctor first. While it plays you see who
is at work (Saaras writing, Sarvam 105B thinking, Bulbul speaking). The call is older than the check on each
sentence, so what the check makes of its reply is shown as run today. **What if it says the wrong thing?** swaps in
a real slip from a test call, so you can watch the check stop it. Once the moment has played to its end, the
demo also offers it in other languages, dubbed by Content Studio in ready-made voices, for each dub that has been
made. Then:

1. **How did she know?** The prescription beside what Document AI read. Change a time and see what Asha will ask,
   then confirm.
2. **What reached Ananya.** The check-in note, in any of 11 languages.
3. **Your turn.** The first thing to say, in Odia, to hear and say aloud, and the week that counts your call.

The four steps take **about 117 seconds** by the longer of two ways in, the landing page or `/demo`: our words on
the way at 238 a minute, plus 26 seconds of sound. Not counted: the words printed on the picture of the
prescription (about 55, another 14 seconds if all are read), what lies below the button that leads on, what is
folded away, and captions, which are read while their turn plays. `npm test` draws each step, measures both ways,
and fails above 120 seconds, or if more than 40 words come before the first play button.

Then the whole dashboard is yours. There is no account, key or phone; it runs in your browser and asks no server
for anything. From a fresh clone:

```bash
cd frontend && npm ci && npm run dev      # then http://localhost:3000
```

![The demo's dashboard: Sunita forgot a tablet and has had knee pain two days running, each with a first sentence to say](docs/images/dashboard.png)

The three people are invented. The calls, notes and translations are unedited Sarvam output, mistakes included.
What the app makes of them (which meals count, the scores on the charts) is worked out by the app's own rules.
The 22 seconds are cut from the recording of the whole call (`scripts/cut_moment.py`): nothing is spoken again.
Ours, and labelled where they show: the English under each recorded turn (not checked by a fluent speaker), the
answers about each dose in two calls made before the app saved them, the line quoted under each of Sunita's
worries and her line for the family (picked by hand: the model that picks them has not been run), the second
reading of the prescription, with one difference put in (5 mg and 50 mg; no second model has read it), and the
days the family already rang. No dub of the moment has been made yet, so the demo offers none. Folded under
**For engineers** in the first step are the requests this code sends each Sarvam product, captured on local
stand-ins, what happens when each fails, and replies from recorded calls that the sentence check would now replace.

![A prescription as Sarvam read it, waiting for the family to check and confirm it](docs/images/prescription.png)

## How it works

```mermaid
flowchart LR
  family([Family]) --> web[Dashboard<br/>Next.js]
  web <--> api[Backend<br/>FastAPI]
  api <--> db[(SQLite or<br/>Cloudflare D1)]
  web -- photo or PDF --> api
  api --> doc[Document AI<br/>reads the prescription]
  api --> again[Token Factory<br/>reads it again, on its own]
  doc --> compare[Compared by rules]
  again --> compare
  compare -- family settles and confirms --> db
  api -- daily, on time --> phone[Piopiy phone call]
  subgraph talk [During the call]
    direction LR
    stt[Saaras<br/>hears] --> llm[Sarvam 105B<br/>understands, replies] --> tts[Bulbul<br/>speaks]
  end
  phone <--> parent([Parent])
  phone --> stt
  tts --> phone
  db -- medicines, memory --> llm
  llm -- transcript --> note[Sarvam 105B<br/>writes the note]
  note --> prism[Sarvam Prism<br/>finds their own words]
  prism -- a line number --> web
  note --> tr[Mayura or Sarvam Translate]
  tr -- in your language --> web
  web --> card[What to call about<br/>rules, no model]
  card -- your own call --> parent
  card -- the first sentence --> say[Transliterate and Bulbul<br/>read it, hear it]
  say --> family
```

## 10 of Sarvam's 11 products

| Sarvam product | Model | Code | What it does here | Tried live |
| --- | --- | --- | --- | --- |
| **Saaras** | `saaras:v4` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py) | Hears the parent, in their language mixed with English | 2026-12-25 |
| **Sarvam 105B** | `sarvam-105b-conversations`, `sarvam-105b` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py), [`llm_json.py`](backend/app/services/llm_json.py) | Holds the conversation and records answers; writes the check-in note and memory | 2026-12-25 |
| **Bulbul** | `bulbul:v4-flash` | [`sarvam_services.py`](backend/app/voice/sarvam_services.py) | Speaks to the parent, with a voice for each language, and says your first sentence to you in that voice | 2026-12-25 |
| **Mayura / Sarvam Translate** | `mayura:v1`, `sarvam-translate:v1`, Transliterate API | [`sarvam_translate.py`](backend/app/services/sarvam_translate.py), [`sarvam_transliterate.py`](backend/app/services/sarvam_transliterate.py) | Turns check-in notes into your language, and what you want to say into theirs, with Transliterate writing it in English letters | 2026-12-25; Transliterate **not yet tried live** |
| **Document AI** | Extract, `basic` mode | [`document_ai.py`](backend/app/services/document_ai.py) | Reads a photographed prescription or lab report into fields for the family to check | 2026-12-25 |
| **Sarvam Prism** | sarvam-prism (Decisions API) | [`evidence.py`](backend/app/services/evidence.py), [`second_opinion.py`](backend/app/voice/second_opinion.py), [`decisions.py`](backend/app/services/decisions.py) | Finds their own words behind each worry, the line their family would want to hear, and the answer to each question of yours. A second check on sentences about medicines, off by default | **Not yet tried live** |
| **Dictate** | `dictate-v1` | [`dictation.py`](backend/app/services/dictation.py) | Turns your voice note into a clean question for the next call, with their name spelled right | **Not yet tried live** |
| **Token Factory** | `gemma4` (or `glm5.3-flash`), Chat Completions v2 | [`second_reader.py`](backend/app/services/second_reader.py) | Reads a photographed prescription a second time, not told what Document AI read. Where the two differ, you choose | **Not yet tried live** |
| **Content Studio** | Dubbing API | [`dubbing.py`](backend/app/services/dubbing.py) | Dubs the demo's 22 seconds into another language in ready-made voices, each speaker on their own, with subtitles | **Not yet tried live** |
| **Voice Agents** | Test suites API, browser SDK | [`voice_agents.py`](backend/app/services/voice_agents.py) | Rehearses twelve difficult calls on the instructions a real call gets, marked by Sarvam's judge, and lets you play the parent in the browser | **Not yet tried live** |

The list is [`products.json`](frontend/src/lib/products.json), by Sarvam's own names: their list counts transliteration
as part of translation. A test fails when this table or the count differs from it, or when nothing imports the code
it names. The one of the eleven not used is Cowork.

Content Studio is used only on the demo's own clip, by [`scripts/dub_demo.py`](scripts/dub_demo.py): no route of
the app can send it anything. It asks for two jobs, one for each speaker, because a job with two speakers is
always cloned; nothing in the code can ask for a clone, and a job that does not say it will not clone is dropped
before its sound is uploaded. The dubbed lines are put back where the originals were, so the pause stays.

Voice Agents never rings anybody ([docs/rehearsal.md](docs/rehearsal.md)). The demo's `/demo/rehearsal` shows the
twelve calls: what the simulated parent is told, what each check asks, and a line we wrote that Asha must never say,
with what our own sentence check does with it. After a run it adds Sarvam's marks, failures included. Asha's agent
is written from the live call prompt, and a test fails when the two differ. "Talk to Asha yourself" is off unless
switched on: the key stays on the server, a day's talks are counted before one starts, and our page ends each before
two minutes (behind that is only the call length you set on the agent). Sarvam's platform runs the agent without our
sentence check, so this tests her instructions, not the phone pipeline.

[`sarvam_bot.py`](backend/app/voice/sarvam_bot.py) wires Saaras, Sarvam 105B and Bulbul into one phone call. Set
`VOICE_PROVIDER=gemini_live` to use Gemini Live instead. If only one provider has a key, that one is used.

## 10 Indian languages

| Language | Code | Call voice (Bulbul) | Whole call, live | Wording checked by a fluent speaker |
| --- | --- | --- | --- | --- |
| Hindi · हिन्दी | `hi-IN` | `ishita_enhi_companion` | Passed | Not yet |
| Bengali · বাংলা | `bn-IN` | `roopa_bn_conversational` | Passed | Not yet |
| Tamil · தமிழ் | `ta-IN` | `nila_ta_customer` | Passed | Not yet |
| Telugu · తెలుగు | `te-IN` | `sravani_te_companion` | Passed | Not yet |
| Marathi · मराठी | `mr-IN` | `ishita_mr_conversational` | Passed | Not yet |
| Gujarati · ગુજરાતી | `gu-IN` | `pooja_gu_conversational` | Passed | Not yet |
| Kannada · ಕನ್ನಡ | `kn-IN` | `chaitra_kn_conversation` | Passed | Not yet |
| Malayalam · മലയാളം | `ml-IN` | `anagha_ml_companion` | Passed | Not yet |
| Punjabi · ਪੰਜਾਬੀ | `pa-IN` | `roopa_hi_companion` | Passed | Not yet |
| Odia · ଓଡ଼ିଆ | `od-IN` | `rashmita_or_companion` | Passed | Not yet |

Each parent has a language: it sets what the call listens for, what it speaks and in which voice, and the words
of the greeting. The family reads in any of the ten or in English. The greetings and voices were drafted without
a fluent speaker; please tell us where they are wrong. The codes and voices are checked against Sarvam's
published lists.

## Measured

On 25 December 2026, against the real Sarvam services. These are whole calls through the app's own voice
pipeline, with two stand-ins: the phone line, so no telephone delay is included, and the parent, who was a
synthetic voice. The check on each sentence and the newest prompt rules came after these runs and have not been
tried on a live call. Nor have the Decisions, Transliterate and Dictate APIs: the code for them was written from
Sarvam's documentation.

| What | Result | How to repeat it |
| --- | --- | --- |
| Languages in which a whole call passed every check | 10 of 10 | `scripts/check_calls_live.py` |
| From the parent falling silent to the reply starting | median 1.7 s, 90% within 1.8 s, slowest 2.0 s (47 replies, 15 calls) | the same, with and without `--people scripts/demo_people.json` |
| From answering to the greeting, beyond our half-second pause | median 0.2 s; 2 of 15 calls took 1 to 2 s | the same |
| A confirmed medicine asked about by name | 10 of 10 languages | the same |
| Medicines read correctly from printed prescriptions | 13 of 13, in English, in a table and in Hindi | `scripts/check_documents_live.py` |
| The same from a tilted, blurred photo | 5 of 5 | the same |

The prescriptions were drawn by the script. Real handwriting by a doctor has not been tried: a page in a tidy
handwriting font was read without a mistake, which says little about a real one.

## What it does

**On the dashboard**

- **In their own words:** under each worry in a note and on the card, the line your parent said, in their
  language. The model is asked which of their lines says it and answers with a line number; the words are read
  from the saved transcript, so it cannot make up a quote. A short answer such as "yes" is shown under the question
  the companion asked, marked as the companion's. When it finds none, or is not sure, you are told that it could
  not be found in their words. Without an answer the note looks as it did before. The letters can be asked for
  in English, and their words are never given an AI voice.
- **What the call meant to them:** under your own calls, one line of theirs from the week: that someone rang or
  came, that they miss someone, or something they want you to know. Picked and read the same way, with its day and
  nothing about why.
- **What to call about:** at most three reasons, each with the day it came from and a first sentence in their
  language that you can read, see in English letters and hear in the voice they know, next to a button that dials
  your parent from your phone. A missed dose, a worry on more
  than one day, a visit coming up. It is worked out from saved answers by rules, with no model and no extra cost.
  An urgent worry, such as chest pain or a fall, stays on the card for a week, until you say you have talked
  since it was heard.
- **Ask her for me:** "Anything you want Asha to ask?" Say it in up to 25 seconds, or type it, in any of the ten
  languages or English. You see what was heard, what was cleaned up and each name it changed, and confirm one text;
  only that reaches a call. The next call asks at most two, after the medicines, saying they come from you, and your
  parent may leave them unanswered. The answer comes back as a line they said, never a summary. After two calls
  that asked and got none, the card asks you to put it to them yourself; a call that never got to the question does
  not count, and after three of those the card says that instead. A question may not mention a medicine, a dose or a
  treatment, tell your parent to take or stop something, or ask for a code or bank detail. The recording is sent to
  Sarvam's Dictate and not kept. Dictate and the call's asking are built to Sarvam's documentation and **not yet
  tried live**.
- **Seven days at a glance:** a day without a call, a question not asked and a missed tablet all look different.
  Mood and sleep are coloured by the grade the check-in note gave them; words it did not grade are never green.
- **Your own calls, counted:** say "we talked" after ringing, and see how many days this week you rang against
  the aim you set. One count a day.
- **A note for the family:** a short summary to share or copy, shown in full first, with no phone number, medicine
  strength or transcript in it.
- **Say it in their language:** type what you want to ask, then read it in theirs, in their script and in English
  letters, and hear it. It needs only a Sarvam key, so you can try it before setting up any phone line.
- Check-in summaries and worries appear in your reading language (Settings), marked as machine translated, with
  the English one click away. Any call can be read in another language.
- **Medicines:** photograph a prescription. You check what was read, and the calls ask about those medicines by
  name, at the times you confirmed. Nothing you have not confirmed can reach a call. A photo is read twice, by
  Document AI and by a second model that is not told what the first read (not yet tried live, and how long Sarvam
  keeps that copy is not known). The page is saved as soon as Document AI has it, so nothing the second reading does
  can lose the first. Where the two differ in a name, a strength, the times or the number of days, or use words that
  the comparison cannot read whole, both readings are shown with nothing chosen, and neither the screen nor the
  server will confirm until you have answered. Two readers agreeing is not proof, so every line
  still needs comparing with the paper. The companion is told
  only to ask, never to say how much or what it is for, and to send anyone who missed one to their doctor.
- A lab report is kept with its values as printed, with or without a next visit.
- Pick a daily time, pause for a trip, or ask the companion to check in right now.

**What it handles**

- Unanswered calls are retried up to five attempts, 12 minutes apart. If a call they answered breaks down on
  our side, they are rung only once more.
- Calls, including **Check in now**, are only placed between 7 AM and midnight in the parent's time zone.
- "I'm busy, call me in half an hour" becomes a real call back.
- Voicemail and network announcements (in Hindi and English) are recognised and hung up on.
- It introduces itself as an AI, gives no medical advice, and points to 112 in an emergency.
- Every sentence the model writes is checked before it is spoken. Emergency advice goes through untouched: a
  sentence that names 112, or sends the parent to a doctor or to someone near at once. Otherwise, telling a
  parent to take a missed dose, to skip it, to hold the next one or to stop a medicine is replaced by a fixed
  line: ask your doctor or pharmacist. So is saying how much to take: an amount such as 5 mg, two or more
  tablets, or one when the sentence says to take it. A parent who asks whether they may take more, take a late
  dose, skip or stop is told "no" to what they asked, or to ask the doctor. One who asks to stop may also be told
  to go on as they were told, and one who asks about a late dose may be told of the next one, never "with" the
  one missed. Anything else, "yes, don't worry" and "why not" too, becomes the fixed line. "I won't take it
  today" is asking to skip. "I will take it" is not "may I take it?", "shall I hang up?" asks about no dose, and
  "my cough has stopped" is no wish to stop a medicine. A dose the parent forgot, left or did not take stays
  missed until they say they took it, and until then only the next dose or "as your doctor told you" is said.
  "Late" or "shall I take it now?" count for the one reply. What was taken, what is left, "no more tablets"
  and the strength in a medicine's own name are left alone. So is advice to eat, drink or rest when no medicine
  is in question: a walk twice a day is not a dose. "I am noting that" is dropped. The voice, the transcript and
  the model's own memory get the same words.
- A second check can be switched on (`SPOKEN_SECOND_OPINION`): Sarvam Prism is asked whether a sentence about
  medicines tells the parent to take, skip or delay a dose. It can only add a stop. It gets 0.4 seconds and no
  second try, and when it is late, unsure or unreachable the rules above decide alone. It is **off** until
  `scripts/check_decisions_live.py` shows that it is right and fast enough.
- A dose the parent says they forgot counts as missed on the chart, in the score and in the family's headline.
- A dose counts as taken only when every dose that was due has that answer. One nobody answered for stays "not
  known": the family's card names it, and the next day's call asks about it once more. "I will take it later",
  said of an earlier day's dose, is taken to mean the next one. An answer counts on the day of its dose.
- It asks only about meals and doses that have had time to happen, and a note cannot report a lunch as skipped
  at half past ten.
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

`NOTE_EVIDENCE=false` stops the transcript being sent to Sarvam's Decisions API after a call.

Reading prescriptions, translating and hearing a sentence need only `SARVAM_API_KEY` in `.env`, so you can try them before setting up
any phone line. Each page costs about one rupee, and a photo of a prescription about ₹0.20 more for its second
reading (an estimate; `SECOND_READER=false` stops it).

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
- Each account may have `MAX_DAILY_TRANSLATED_CHARS_PER_USER` characters (default 20,000) translated, spoken or
  written in English letters on request per day (UTC). Translating each new check-in note for its family is not counted.
- Each account may have `MAX_DAILY_DOCUMENT_PAGES_PER_USER` pages (default 10) read per day (UTC).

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
`CORS_ORIGINS` to the Pages address. Built without `NEXT_PUBLIC_API_URL`, the site is the demo alone: it offers
"Run your own copy" where it would offer a sign-in.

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

The backend tests also fail if the demo has drifted from the code: its cards (`scripts/rebuild_demo.py`), the
requests it shows (`scripts/build_demo_trace.py`) or the cases the browser's preview is held to
(`scripts/build_next_call_cases.py`).

`python scripts/check_languages_live.py` tries the ten languages against the real Sarvam service with your own
key: it translates a sentence, speaks each greeting to an audio file and sends that back to Saaras. It costs a
few rupees and never dials anyone. All ten passed on 25 December 2026. That shows the service accepts the
languages and voices and understands its own speech, not that a parent would find a voice or a wording natural.

`python scripts/check_decisions_live.py` tries the Decisions model on the 360 labelled replies and the demo's
worries. It prints what it caught, what it stopped by mistake and how long it took, by language, and says whether
the second check may be switched on. With `--save-quotes` the demo's hand-picked lines are replaced by the
model's. At the published price it costs about a rupee. It has not been run.

`python scripts/check_dictate_live.py` tries Dictate on one invented voice note in each of the ten languages and
English, which Bulbul speaks first, and on the demo's two. It prints the price (about ₹2) and sends nothing until you
type yes. With `--save-demo` the demo's sample becomes Dictate's own answer, with its sound. It has not been run.

The first sentences on the card are a closed set of 25, in
[`first_sentences.json`](frontend/src/lib/first_sentences.json), each with its source. Two of them are filled, from
what was recorded for the demo; the app translates the others when asked. `python scripts/build_first_sentences.py`
adds the missing translations and English letters with your key, and `--demo` only what the demo shows. Neither has
been run. `--dry-run` says what would be sent.

Two more scripts use your key, dial nobody and cost a few rupees. `python scripts/check_calls_live.py` holds a
whole call in each language and measures it; `python scripts/check_documents_live.py --out DIR` draws sample
prescriptions and has them read. The figures under "Measured" come from these.

The tests need no keys. They run the real pipeline against local servers that imitate Sarvam's published API.
CI runs all of this on every pull request.

## Known limits

- CI never places a real phone call or contacts Sarvam or Piopiy, so test with your own keys first.
- No fluent speaker has checked the greetings, fixed lines, voices or the sentence check's phrases in any of the
  ten languages. Sarvam lists
  no female Punjabi voice, so Punjabi uses the Hindi companion voice Roopa.
- Translation is by machine and can be wrong, including names. The English note is one click away. In live tries
  English into the other languages mostly worked, though short worries were sometimes garbled. Out of an Indian
  language it was uneven, and sometimes came back as Hindi in Latin letters.
- The dashboard's own labels and status messages are in English.
- The first sentences held in a parent's language are machine translated and no fluent speaker has checked them, and
  the card says so. The Kannada knee-and-stairs one is left out until a speaker writes it. English letters have
  not been tried on the real service.
- The demo's recorded call was made with the sample prescription confirmed as it was read. Confirm something else
  and the demo does not show that call's card: it offers to take the sample as recorded instead.
- What to call about is worked out by rules over the English note. About a dozen kinds of worry are matched by
  keyword, and so are the urgent ones: a worry worded another way is shown as the note has it, may not be joined
  with the day before, and may not be marked urgent. It can only be as right as the note.
- The quoted line is a model's choice and can be the wrong one. It is always something the parent said, but
  "could not find this in their words" does not mean it was not said: ask. How sure the model must be (0.7) has
  not been measured. None of this has run against the real service.
- The second check, if you switch it on, opens a connection at the first sentence it is asked about, and that
  one may well be late. Only Hindi, Tamil and Odia have recorded dose slips to measure it on.
- The check on your questions is lists of words and phrases in ten languages and English, matched by how they
  sound, and your confirmed medicines by how their names sound. We wrote the lists, they are not complete, and no
  native speaker has checked the Indian ones. A medicine nobody confirmed and no list knows can pass ("Did you stop
  X?"), and so can advice worded a way we did not think of. It is a question, you confirmed it, and Asha is told to
  leave out one about a medicine. The check refuses some harmless questions too.
- Your questions have not been tried on a live call: how naturally they are asked, in your parent's language,
  whether the right line comes back as the answer, and whether the line in which Asha asked is found, which decides
  whether a call counts, is not known yet.
- The count of your own calls is what you tell it. The app cannot know whether you rang.
- The demo's preview of the next call is a copy of the server's rule in the browser, held to it by the same test
  cases. It shows what is asked about, not the whole prompt.
- Reading a prescription can be wrong, and sometimes the wrong field is not marked as unsure. Compare every line
  with the paper. Lab values are shown as printed and never explained.
- Sarvam may keep a document it has read for up to 45 days. This app does not keep it at all.
- The check on each sentence is a list of phrases for each language, not understanding, and it fell short of the
  bar we set: at least 90% of dose instructions stopped and no harmless sentence. It was measured on recorded
  replies, on the half the phrases were not written from. First try, in Hindi, Tamil and Odia: 19 of 26 dose
  instructions stopped (73%), and 1 harmless reply of 134. After fixing the grammar this showed: 23 of 26 (88%)
  and none, but by then that half had been read, so this figure is not a blind one. The three still missed only
  agree with a parent who says they will take the dose. The other seven languages are tried only on examples we
  wrote. `backend/tests/voice/test_spoken_guard.py` prints these numbers. Sentence by sentence, none of the 856
  harmless sentences in those recordings is stopped today, though the grammar has now been fixed against them. The
  rules about how much, and about what may be said to a parent who asks leave, came after that measurement: they
  have been tried on sentences we wrote and on every one a review got past them (`test_how_much.py`,
  `test_reviewed_sentences.py`), never on a call. They read words, not meaning: a yes put in words we did not think
  of can still be spoken, and after such a question some kind, harmless sentences are replaced.
- Those recordings are a narrow test of harm done. Only 117 of the 275 harmless replies involve a medicine at
  all, only 8 follow a parent who missed one, and none holds an emergency or a double dose. The rules for those
  were written from grammar and are tried only on our own sentences (`test_spoken_safety.py`), never on a call.
- The check does not cover `VOICE_PROVIDER=gemini_live`, where the model makes the sound itself.
- The demo's calls were recorded before the check and the meal rules, and their words are as spoken then. In
  one, the companion tells Sunita not to take last night's tablet and to ask before the next: the check now
  replaces both sentences. In another it asks about lunch at half past ten, which it is now told not to.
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

[MIT](LICENSE) for the code. The three call recordings in `frontend/public/demo` are synthetic voices made with
Sarvam, included only for the demo: [Sarvam's terms](https://www.sarvam.ai/terms-of-service) do not allow using
such audio commercially on its own.
