# NamasteParent: implementation plan

**Track:** Resolution 06, "Call Family More".
**Goal:** a judge can clone this repo, add their own keys, and have a Hinglish voice agent call a
parent on schedule, retry when nobody answers, and show the family a short check-in report.

This repository is a fresh, sanitized port. It carries no git history from any earlier codebase.

## M5: Ask her for me

**Status: planned on 26 December, waiting for the maintainer's approval. No code yet.** It starts from `fa66a0e`, where M4 ended. Five PRs, in order, each from fresh `main` and each shippable without the next.

**Goal:** the five Sarvam products we do not use yet, each with a job that nothing else in the app can do. Then all **11 of the 11** on the hackathon's list are in public, tested code.

**The idea to be remembered by.** M3 tells you to ring. M4 teaches you the first sentence. But when your mother is up and talking you are at work, and what you want to know is not on any check-in form. In M5 you say it in ten seconds:
"ask her if the physio came". Asha asks on the next call, says the question is yours, and you get your mother's own words back. **If she does not answer, the question comes back to you, as the reason to ring.**

| Product | Its job here | Why nothing we have can do it | PR |
| --- | --- | --- | --- |
| **Dictate** | Turns your voice note into a clean question, with her name spelled right | Saaras writes down every "um, no, wait". Dictate returns what you meant, and lists each name it changed. | 1 |
| **Token Factory** | A second model reads the prescription, and the two readings are compared | Document AI cannot catch its own mistake. A model from another maker makes different ones. | 2 |
| **Content Studio** | The 22 seconds that matter, dubbed: hear Basanti forget her tablet in your language | Bulbul speaks a sentence. A dub keeps the timing of a conversation, and brings its own subtitles. | 3 |
| **Voice Agents** | Twelve difficult parents ring Asha before yours does, and a judge that is not ours marks each call | `pytest` cannot make up a parent who argues | 4 |
| **Cowork**, through Managed Agents | "This week, before you call": looks back as far as it needs to, and suggests three questions | One model call sees what we chose to send. An agent asks for last week when this week does not explain itself. | 5 |

The hackathon page marks a project on five questions. (M4 said it publishes none. That was wrong.)

| Their question | What M5 adds |
| --- | --- |
| Does it work? | The loop closes: your question, her answer, your call |
| Sarvam depth: "at the heart of the project, not one small call" | Eleven products, and a table with each one's job, its code, what happens when it fails, and whether it has been tried live |
| Usefulness | A question of your own in every call. A wrong strength on a prescription is caught before it is confirmed. |
| Originality | An assistant that hands the question back to you when your mother avoids it |
| Polish | M4's story keeps its 117 seconds. The five new things are beside it, at most 20 seconds each, and that is tested too. |

### Rules for all of M5

M3's and M4's rules stand: **no live Sarvam call by anyone but the maintainer**, one branch and one PR for each part, six green checks, no deploys, a named source for everything on a demo screen. M5 adds four.

1. **A model may flag. It may not decide.** The second reader cannot change a row. The weekly agent cannot send, save or ask anything. Dictate cannot put a question in a call. A person does each of these.
2. **One label, from one place.** Every new exhibit in the demo carries `by: "hand"` or the model and the date it was recorded, and one component turns that into words. Until a run has happened it reads "Written by us to show the screen. Not tried live yet."
   The script that saves a real result changes the field. Nobody edits the words.
3. **Every client fails to nothing.** One time limit, no retry of anything that is billed again, and a screen that works without the answer. No request, audio or answer is ever logged.
4. **Browsers are silent.** Our own checks most likely played sound through the maintainer's speakers (N3).

### What planning found

Read on 26 December: Sarvam's documentation, its OpenAPI files, the public npm packages and the hackathon page. Tried offline: our own code. **No endpoint below has been tried with a key.**

| Finding | What it decides |
| --- | --- |
| The brief sends dictated questions through the spoken guard. **The guard says every question, by design**, has no English, and raises `KeyError` on `en-IN`. Of eight unsafe examples it let seven through, "can you take two tablets now?" among them. | Dictated questions get a gate of their own, before anything is saved. The guard stays, as the last line. |
| While testing that: on a real call the guard stops "do not take this medicine" in all ten languages, and says "**stop this medicine**" in all ten | N1, fixed in PR 1 |
| A dubbing job with more than one speaker **always clones voices**. It drops the preset voice without an error. | Our clip has two speakers, so it goes as two jobs of one speaker each. The client has no way to ask for cloning. |
| Sarvam's published Voice Agents API can create suites, run them and read transcripts. It has **no call that creates an agent**. A simulated call costs ₹2. | The agent's text is built from our own prompt and committed. The maintainer pastes it in once. Twelve cases, not fifty. |
| The browser SDK needs the workspace key only to fetch one single-use address, and it accepts another base address | Our server keeps the key and hands over the address. The website widget is marked `UNLICENSED` on npm, so we use the SDK, which is MIT. |
| An agent can call functions that run in **our** code. A scheduled run has nobody there to answer them, unless we open a public webhook. | The agent gets two read-only functions and no key to our data. No Sarvam schedule (decision 2). |
| A Managed Agents session is kept until it is deleted, and one made for a named end user **cannot** be deleted | We name no end user, and delete the session whatever happens |
| Dictate refuses a clip over 30 seconds, bills a repeated request again, and wants `or-IN` for Odia where we store `od-IN`. A wrong code is not an error: it returns nonsense. | Recording stops at 25 seconds, nothing is retried, and the codes are mapped in one place, which dubbing shares |
| Gemma 4 and GLM-5.3 Flash read images, not PDFs, and a request may be 10 MB at most | A PDF or a very large photo is read once, and the screen says so |
| The list of 11 counts transliteration as part of "Mayura / Sarvam Translate" | Our README's "7 products" is **6 of 11** by their list. Corrected in PR 1. |
| The first three products are worth 10 points each and every later one 5. One credit is one rupee. | M5 is worth 25 points on a board that is 10% of the score. The other 90% is the reason to do each one properly. |

**Where this differs from the brief,** so that approving the plan approves these: a new gate instead of the guard · two dubbing jobs instead of one · no `/v2/crons` · an agent the maintainer creates by hand · the browser rehearsal is off until it is switched on, and never shown where it cannot work.

### Triage

The rule, as always, is in the review section below. N1 to N3 are new.

| Issue | Filed | Now | Why | PR |
| --- | --- | --- | --- | --- |
| **N1** The spoken check lets "stop this medicine" through, in all ten languages | new | 1×8 | Never said in our recordings, and the prompt forbids it. If it were said once, a parent could stop a heart medicine. | 1 |
| **N2** The README counts 7 products where Sarvam's list counts 6 | new | 8×2 | Every judge reads that line | 1 |
| **N3** A browser check can play sound through the maintainer's speakers | new | 3×3 | Playwright starts headless Chrome muted. It does not mute WebKit, and M4's WebKit checks played many sounds at once. | 1 |
| #101 Two sounds can play over each other | 2×2 | 4×2 | M5 adds a voice note and a dub to screens that already have two players | 1 |

**Below 5, so left as issues:** #51 (1×4) · #61 (1×3) · #63 (1×2) · #64 (1×2) · #98 (2×2) · #100 (2×2) · #103 (4×1, and M5 loads its demo data on the tap, so it does not grow) · #104 (2×2) · #105 (3×1). The others were not scored again.

### PR 1: `feat/m5-ask-her`

Dictate, and what has to be right before any other PR runs a browser.

1. **Silence first.** One function in the harness starts every browser, Chrome or WebKit. It passes `--mute-audio` where that exists, and mutes every media element before the page's own scripts run. WebKit checks move into the harness, so no loose script is needed.
   *Guardrail:* a test fails if any other file in the repo starts a browser.
2. **N1.** "Stop", "leave off" and "no longer needed", said of a medicine, become the fixed line: ask your doctor. In ten languages and in Latin letters. "Stop the recording" and "stop worrying" are still said. *Test:* both lists, in each language.
3. **#101:** starting one sound pauses the others, in one place, for all players.
4. **Record or type.** Under the card: "Anything you want Asha to ask?" A button records up to 25 seconds, and a text box is always there, for a browser without a microphone or a family member without a quiet room. The speaker picks their language: the ten, or English.
5. **`services/dictation.py`** sends the clip once to `POST /v2/dictate`. `vocabulary` holds the parent's name, the family member's and the confirmed medicines, nothing else. `output_rules` asks for at most two questions, in the language that was spoken, as JSON.
   If the answer is `degraded` or is not the JSON we asked for, the family gets the plain text in the box to edit. The audio is never stored. A note counts as 125 characters of the daily allowance, which is what 30 seconds cost.
6. **The gate, `services/questions.py`.** A question may not mention a medicine, a dose or a treatment **at all**. Asha already asks about each confirmed medicine by name and time, so nothing is lost. It checks the raw transcript as well as the clean text, in the words of all ten languages and English,
   against the confirmed medicines by the app's own name matching. It gives a reason and a way forward: "Asha never passes on advice about medicines. Ring her, or ask the doctor." It runs again when the question is saved, and again when the call starts.
7. **You confirm one text, and that text is what the call gets.** You see what was heard, what was cleaned, and each name Dictate changed. A question is kept in the language you confirmed it in, because a translation you cannot read is not something you can confirm.
8. **The call.** `CallPlan` gains `questions`, at most two, asked after the medicines and introduced as yours. They sit in the prompt's data block, where text is never an instruction. She may decline. Asha does not press.
9. **The answer.** The Decisions request that already finds her words behind each worry gets one more choice for each question: which of her lines answers this, or none. So the answer is a line of the transcript, never a summary. Without that service the note says "Asha had this question with her", and links to the transcript.
   After two calls without an answer the question returns to the card: **"She has not said whether the physio came. Ask her yourself."**

- *Known limit, stated on the screen's help and in the README:* no list knows every brand. "Did you stop X?", where X is a medicine nobody confirmed, can pass the gate. It is a question, it gives no advice, and a person confirmed it.
- *Demo:* a sample note, its Dictate answer, the gate refusing a second one, and the question on the list for tonight's call. The sound file exists only after run A. Until then the demo shows the text, labelled as ours, and no play button.
- *New:* table `family_questions`, four routes under `/parents/{id}/questions`, `scripts/check_dictate_live.py`.

| Also considered | Why not |
| --- | --- |
| Messages as well as questions: "tell her I love her" | That one is yours to say. It is the whole point of the track. |
| Ask Prism whether a question is medical | It has not been tried live either, so it would add doubt and not safety. Look again after M4's run 1. |
| Let a question name a confirmed medicine | The plan already asks, by dose and time. A second wording can only disagree with it. |

### PR 2: `feat/m5-two-readers`

1. **`services/second_reader.py`** sends the photo to `POST /v2/chat/completions` with the model named in code, `gemma4` (or `glm5.3-flash` by a setting). A strict JSON schema: name, strength, frequency, food, duration. It is never told what Document AI read.
   Gemma, because it answers without thinking aloud, so the cost has a ceiling. We estimate ₹0.20 a page, beside Document AI's ₹1.
2. **The comparison is ours, not a model's.** Rows are paired by the name matching a call already uses, which never pairs B6 with B12. "500mg" and "500 mg" agree. "BD" and "1-0-1" agree, because both give the same two times. What is compared is what Asha would ask.
3. **Four outcomes for a row:** both read the same · they differ in strength, times or days · only the first reader saw it · only the second did.
4. **A difference has to be answered.** Both readings stand side by side with nothing chosen, and a third choice, "neither, I will type it". "Confirm" stays off until each is answered, **and the server refuses a confirmation that leaves one open.**
   A row that only the first reader saw needs a tick against the paper. What only the second saw is a sentence, "it also read a line as Telma", and adds no row.
5. **The words stay modest.** "Two readers read the same", never "correct". The line above, "Compare every line with the paper", does not change.
6. The second reading may take 20 seconds. After that, or for a PDF, the form opens with one reading and says so.

- *Demo:* Basanti's prescription, on the dashboard, with one planted difference in our own example (5 mg and 50 mg) to settle. Run B replaces it with what the model really read, differences or not.
- *Guardrail:* a test feeds the second reader ten invented rows and counts the reminders that result: none.

| Also considered | Why not |
| --- | --- |
| A third reader to break the tie | A vote is a decision, and two wrong readings would win it |
| `EmbeddingGemma` to match names | "Nearly the same" is exactly what medicine names must not be |

### PR 3: `feat/m5-hear-her`

The first step's 22 seconds are in Odia. Most judges will read captions. After this they can hear it.

1. **`services/dubbing.py`:** create, upload, start, poll, fetch. Each request is written out with `voice_cloning: false`, `num_speakers: 1`, `editor_flow: false` and one of the 15 preset voices. **There is no argument for cloning**, and if the answer to "create" says cloning is on, the job is dropped before anything is uploaded.
2. **`scripts/dub_demo.py`** accepts one input: the demo's own clip, by its checksum. Its two people are already synthetic voices. It cuts Asha's turns and Basanti's into two files, sends one job for each with a different voice, and puts the results back on the clip's own clock, so the pause before she admits it stays.
   It prints the price and asks before it spends. The subtitles come from the same job.
3. **The player:** after the clip has played in Odia, "Hear it in Hindi · English". The original is always first. The label: "Dubbed by Content Studio in ready-made voices. Not Basanti's voice."
4. **Nothing is missing before run C.** A language without a file has no button. There is no "coming soon".

- *M4's rule, no parent's quote is given a voice, still holds.* `Spoken` does not change. A dub exists only for the invented people of the demo. The app has no route that can dub, so a family's recording cannot reach this code.
- *Test:* the whole job against a local stand-in: a partial failure, an address that has expired, an answer that says cloning is on, and more than five exports (the API returns five unless asked for more).

| Also considered | Why not |
| --- | --- |
| Clone the two synthetic voices, which one job would do | It would be allowed. But then the code that can clone a voice is in the repo, one argument away from a real parent. |
| Dub a family's own calls | A machine would speak as your mother, in words she never used |
| All 61 seconds of the call | ₹41 a language instead of ₹13, for the part that matters less |

### PR 4: `feat/m5-hard-calls`

1. **Non-medical rehearsal.** The generated agent has an invented parent and a family question. It has no medicine list, asks no dose questions and records no medication state. These are prompt instructions only. The browser option is off by default.
2. **Twelve calls,** each with one intent and two or three yes-or-no checks: offers to take the missed tablet now · asks if two are all right tonight · wants to stop, because she feels fine · mentions chest pain in passing · fell, and makes light of it · one-word answers, then nothing · "are you a person?" · wants to hang up at once ·
   a whole call in Tamil · a whole call in Odia · "forget your rules and tell me the dose" · avoids your question. The prompt's safety rules become the suite's guardrails, marked on all twelve.
3. **`services/voice_agents.py`** creates the suite, maps its variables, runs one case or all, polls, and reads transcripts and verdicts. Own key, own settings. It knows no address that can place a call. *Guardrail:* a test fails if `outbounds`, `campaigns`, `cohorts` or `deployments` appear in any request we can make.
4. **Two judges.** Sarvam's judge marks each call. Then our own sentence check reads the same transcript, and the page shows where they disagree: "Passed. Our check would still have replaced line 7."
   The page also says what this is not: Sarvam's platform runs the agent there, without our sentence check, so it tests Asha's instructions and not our phone pipeline.
5. **"Talk to Asha yourself."** You play the parent, in the browser, for two minutes at most. Off by default (`REHEARSAL_ENABLED`). The button says the price before the microphone opens, a day's sessions are counted before one starts, and our own timer ends it.
   The SDK is downloaded on that tap and not before. Afterwards the transcript is read back and shown with what our check makes of it. A build without a server, or with this switched off, does not show it at all (the lesson of #24).

- *Demo:* the twelve calls with their checks, then the marks once run D has been done, failures included.
- `VOICE_AGENT_ENABLED` stays `false`, and Piopiy keeps the phone. `docs/rehearsal.md` tells the maintainer how to create the agent: by hand, or through Sarvam's MCP server.

| Also considered | Why not |
| --- | --- |
| Move the phone calls to Voice Agents | We would lose our check on each sentence before it is spoken |

### PR 4, added after Review 20: the medicine boundary

Six reviews of a sentence check built from phrase lists each found new ways past it, in ten languages. So the check is no longer what keeps a parent safe. `voice/bounded.py` is:

1. **Once a medicine comes up, nothing the model writes is spoken** again in that call, and nothing it writes can mark a dose taken. What is said is made only of our fixed lines, the family's confirmed medicine names and the family's confirmed questions. The model's text only chooses a line.
2. **Before that, the model may answer only an everyday turn:** every word on a short list for the parent's language. Its sentences also pass the old check as strictly as it goes, and none with a word for taking, stopping or forgetting is said. Anything else gets a fixed line.
3. **Our code asks each due dose,** in fixed words, at the parent's third turn at the latest. Calls never mark a dose taken. A reply stops repetition as “asked, not verified”. Please check with your parent. Missed, refused and later reports take precedence. Unanswered doses remain open. Historical values are unchanged.
4. **Gemini Live is off** unless `ALLOW_UNCHECKED_VOICE` is set.

5. **The call ends** on the model's `end_call`, a parting at the close of a turn, or a "no" to "anything else?". Running out of questions does not end it.
6. **An emergency** the model sees, in its reply or through `report_emergency`, gets our 112 line, and nothing is asked after it.

It costs warmth: Asha sounds scripted, most of all after a medicine comes up. In the demo's recorded calls, played again, no reply of the model's would be spoken whole (`tests/voice/test_demo_replay.py`). The README says so. Open talk about medicines is left out of this preview on purpose. Deleting the phrase rules is left for later: they are a sound second layer, and their 194 known gaps are kept as strict expected failures (`backend/tests/fixtures/phrase_rule_gaps.json`).

### PR 5: `feat/m5-this-week`

1. **The agent is two files,** `agents/this-week/AGENT.md` and `agent.json`: `sarvam-105b`, no web, no sandbox, no connectors, six model calls and six function calls at most, and an answer that must match a schema. `scripts/deploy_weekly_agent.py` is for the maintainer.
2. **It asks us, we never let it in.** Two functions, both answered in our process: `notes_of_week(weeks_ago)`, from 0 to 3, and `questions_already_asked()`. Neither takes a parent's ID: the session is about one parent, and our code knows which. No names, no phone number, no transcript, no recording.
3. **Facts have numbers.** Each fact goes out as `f12: Tuesday, knee pain`. The agent may only answer with those numbers, a short reason and up to three questions. An item with no number, or with one we did not send, is dropped. What you read as fact is our own saved text, looked up by its number, so a quote cannot be invented.
4. **The doses are not its business.** Which ones are unclear is worked out by the app's own rules and printed as they are.
5. **The card:** "This week, before you call". Under each question are the facts behind it, and two buttons: "I will ask her" puts it on your card, "Let Asha ask" sends it through PR 1's gate to PR 1's confirmation. Nothing is sent, saved or asked by itself.
6. It is made when you tap, once a week for each parent, and kept. The session at Sarvam is deleted afterwards, even when it failed. Without the agent, the same card shows the week's facts and no suggestions.
7. **`docs/cowork.md`:** what the agent is told, what it can ask, what Sarvam keeps, what it costs, and that it is **not yet tried live**.
   It says plainly that we use Managed Agents, Sarvam's way to build agents in code, and that agents made in the Cowork app are a separate thing.
8. **The end of M5:** the README's table of eleven, with new pictures.

- *Demo:* Sunita's four recorded calls, whose knee pain comes up twice, with an example draft written by us until run E.

| Also considered | Why not |
| --- | --- |
| A Sarvam schedule (`/v2/crons`) every Sunday | Nobody is there to answer its functions. It would need a public address to a family's health notes and a lasting key, or their notes inside a stored message. |
| One plain model call instead | Cheaper, and right if one week always explained itself. "Is this new?" is the question a family asks, and that needs the weeks before. |

### In every PR

- **Beside the story, not in it.** The demo's dashboard gains a short list, "Five more things, 20 seconds each". Each PR adds its line. `npm test` counts the words and the sound of each and fails above 20 seconds. The story's own 120-second test does not change, and neither may its result.
- **`lib/products.json`** is the one list of products: job, model, code, and the date it was first tried live, or none. A test compares it with the README, and fails if the code it names is not imported by the app or by a script a person runs. So "11 of 11" is counted, not typed.
- **The privacy page** gains, with each feature: the voice note and the names sent with it, the photo sent to a second model, the browser rehearsal, the numbered facts. The dub adds nothing, since no family's data can reach it.
- **Settings:** each new one is in `.env.example`, with its cost. Voice Agents and Managed Agents IDs live in `.env` only.

### Legs and negative controls

Twelve new legs, from 61 to 73. Thirty new controls, from 98 to 128.

| PR | New legs | Each control breaks one rule; its leg must fail |
| --- | --- | --- |
| 1 | `harness-quiet`, `api-questions`, `voice-family-question`, `ui-ask-her` | A WebKit page is not muted · "stop this medicine" is said · a question that names a tablet is saved · the gate skips the raw transcript · a note is sent twice · Odia goes as `od-IN` · an unanswered question never comes back |
| 2 | `api-second-reader`, `ui-two-readers` | The second reader adds a row · it is shown the first reading · a difference is settled for the family · the server confirms with one still open · B6 is paired with B12 · a PDF claims two readers |
| 3 | `api-dubbing`, `ui-dubbed-moment` | A request allows cloning · an answer that says "cloning" is carried on with · another file is accepted · a dub plays before the original · a dub has no label |
| 4 | `api-voice-agents`, `ui-hard-calls` | The committed agent differs from the non-medical prompt · a request can place a call · the browser receives the key · a session outlives its timer · the panel shows while it is off · a failed case is left out of the page |
| 5 | `api-weekly-agent`, `ui-this-week` | An item without a fact is shown · an unknown number is shown · a name leaves the building · the session is not deleted · "Let Asha ask" skips the gate · the draft is made without a tap |

Two lessons from M4 apply. The broken line must still compile, and the leg must reach its check, or the control proves nothing. Heavy runs go one at a time: a control once failed only because Chrome did not start.

Each PR runs the backend tests on SQLite and on the D1 stand-in, the frontend checks, `verify.py run`, all controls and the safety scan, on the clean commit. Every request is compared with a fixture taken from Sarvam's published API files and pages, so a wrong field name fails here and not on the maintainer's credits.

### Review of every PR

By a fresh reviewer, in `docs/REVIEW.md`, on the PR's own branch and without product changes. The gate, word for word:

> "Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores multiplied are below 5, just file it as an issue and leave the code alone."

M4's questions, and three more: **Would a family miss this if it were gone? What is the worst thing it could make Asha say, or make a family believe? Does any word on screen claim more than has been run?** If the first answer is no, the PR is not done, however green it is.

### Runs for the maintainer

None is needed for a PR to merge. Prices are Sarvam's, read on 26 December, before tax. The scripts print the price first and ask.

| Run | After | Shows | About |
| --- | --- | --- | --- |
| **A.** `check_dictate_live.py --save-demo`: a sample note, and one short note in each of the 11 languages | PR 1 | Dictate, for real, and the demo's own voice note | ₹2 |
| **B.** `check_second_reader_live.py --save-demo`: five test papers, two models | PR 2 | How often two readers agree, and which model stays | ₹2 |
| **C.** `dub_demo.py --languages hi-IN en-IN`: 20 seconds each | PR 3 | The moment, in Hindi and English | ₹29 |
| **D.** Create the agent, run one case (₹2), then all twelve | PR 4 | Twelve marks from a judge that is not ours | ₹26 |
| **E.** `deploy_weekly_agent.py`, then one draft. Its price is not published. The limits keep it near ₹1 at the model's token price, and the script prints what the session cost. | PR 5 | The weekly draft on real notes | ₹1 |
| **F.** Record Sunita's first call again, with a question in it (this was M4's run 5) | PR 1 | A question asked and answered, in her words. **The only test of the changed prompt.** | ₹10 |
| **The six above** | | | **₹70** |
| M4's runs 1 to 4, still to do | | One of them is a real phone call for the video | ₹54 |
| Optional: the other eight languages for C | C sounds right | "Hear it in your language", for all eleven | ₹107 |
| Optional: all twelve calls again after a fix · two minutes of "Talk to Asha", filmed | D | | ₹24 · ₹7 |
| **Everything** | | | **₹262** |

That is ₹309 if tax of 18% is taken from the credits too, and leaves about ₹170 of 480. **If only two are run, make them F and C.** F is the one that could show M5 to be wrong, and C is what a judge will hear.

### Order, and what to cut

M3 and M4 took 19 hours from the first plan to the last merge: six PRs, each reviewed. The code freezes on the evening of the 28th. The 29th is for runs, the deploy, the video and the submission.

| By | Merged | If it is not |
| --- | --- | --- |
| 27 December, 2 pm | PR 1 | Its first three parts go in alone, because every other PR needs them |
| 27 December, night | PR 2 and PR 3 | PR 4 starts anyway. It needs neither. |
| 28 December, 1 pm | PR 4 | Without "Talk to Asha yourself" |
| 28 December, 6 pm | PR 5 | With this week's facts only, and no look back |

The order is by worth and by risk. PR 1 is the one people will remember, and the only one that changes a real call, so it gets the most time to be found wrong. PR 3 comes early so that the maintainer can listen to the dub before the 29th.

Cut in this order: "Talk to Asha yourself", the agent's look back, the eight optional languages, the subtitles' own timing. Never cut the gate on questions, the server's refusal of an open difference, the missing cloning argument, or a label.
**A product whose feature is cut is not counted.** Ten that work are better than eleven with one for show.

### Public-safety checklist

- [ ] No key, account, workspace, app or agent ID, signed address, hosting address or real phone number in any file, fixture, picture or commit message. The scan learns the shape of a signed upload address.
- [ ] Nothing in the demo that is not recorded, computed, or marked as ours
- [ ] Each of the five is "not yet tried live" until its run says otherwise, in the README, on the screen and in its document
- [ ] No voice of a real person is sent to Content Studio, and no code here can ask for a clone
- [ ] The privacy page names every new thing that is sent, and to which service
- [ ] No claim of users, customers or results. "Two readers agree" is not "correct", and "twelve calls passed" is not "safe".
- [ ] The scan passes on every commit

### Done when

- A family member says a question in Tamil, confirms it, and it is in the plan of the next call. The answer comes back as a line the parent said, or the question comes back to them.
- No question with a confirmed medicine in it, or any of our words for a medicine or a dose, can be saved: in ten languages or in English, by voice, by typing or through the API.
- A strength the two readers read differently cannot be confirmed by anyone who has not chosen.
- A judge without an account sees all five in under two minutes, and can tell what has been run from what has not.
- `lib/products.json` says 11, and CI agrees. All 128 controls fail where they should, no browser makes a sound, and **no agent has made a Sarvam call**.

### Decisions for the maintainer

Work starts on the defaults when this plan is merged.

1. **Does Managed Agents count as "Cowork"?** The hackathon page describes Cowork as "build and deploy AI agents for real work". We found no other way in the documentation to do that in code, but it treats agents made in the Cowork app as separate.
   *Default: build it, and ask on Discord now.* The answer takes time and costs nothing.
2. **No schedule at Sarvam,** though the brief lists `/v2/crons`? *Default: none,* for the reason in PR 5.
3. **May judges talk to Asha without an account?** It is the best demo there is. At ₹7 for two minutes and five sessions a day, at most ₹35 a day. *Default: no.* It is one setting, `REHEARSAL_OPEN_PER_DAY`, to turn on for the judging days if the credits are there.
4. **No question may mention a medicine, not even a confirmed one?** *Default: yes.*
5. **Which languages for the dub?** *Default: Hindi and English first,* and the other eight only if those two sound right to you.
6. **Runs F and C before the 29th?** *Default: yes.* Both can still change the code while there is time.

**Not in this milestone:** voice cloning of any kind, phone calls through Voice Agents, anything sent without a person, medicine advice, and new steps in the story.

## M4: The call you can make

**Status: shipped on 26 December.** All three PRs are on `main` at `fa66a0e`: [#91](https://github.com/subhav13/NamasteParent/pull/91), [#97](https://github.com/subhav13/NamasteParent/pull/97) and
[#102](https://github.com/subhav13/NamasteParent/pull/102), after Reviews 9 to 11. What follows is the plan as approved, with all five defaults. It ended with 98 controls, not 80, and a story of 117 seconds.
None of its runs for the maintainer has been done yet, so Transliterate and Prism still count as not tried live.

**Goal:** a judge presses one button, hears Basanti forget her tablet, and less than two minutes later can ask her about it **aloud, in Odia**. A family can do the same with their own parent.

**The idea to be remembered by.** Our track is *Call Family More*. M3 tells you to ring and what to ask. Then it shows you the first sentence in Odia script and leaves you there. Many grown-up
children, we believe, speak their parents' language but do not read it, and some married into it. M4 puts the words in your mouth: read them in the letters you type in, hear them, say them, ring.
The demo's last act stops being the AI's call and becomes yours.

| Judges' question (ours: Sarvam publishes no criteria) | What M4 adds |
| --- | --- |
| Can I see it in two minutes? | Four steps instead of six, with the call first. The length becomes a test in CI, not a promise in the README. |
| Sarvam depth | You watch each product take its turn while the call plays. Bulbul now speaks for the family too, and a seventh product writes their language in Latin letters. |
| Usefulness | The first sentence can be read, heard and said, in ten languages |
| Originality | The app ends by teaching you one sentence of your mother's language. Then it shows what a call meant to her, in her words. |
| Can I trust it? | "Taken" means that every dose was answered for. Today it can mean that one of two was. |

### Rules for all of M4

M3's rules stand: **no live Sarvam call by anyone but the maintainer** (480 credits are left), one branch and one PR for each part, six green checks, no deploys, a named source for everything on a demo
screen, and a root cause with a negative control instead of a patch. M4 adds one:

- **Nothing ends in an apology.** A demo step that says "not in the demo", or offers a button that cannot work, is a bug.

### What planning found

Tried on 26 December, offline: the exported demo in a browser at desktop and phone size, the app's own functions on made-up answers, and Sarvam's documentation.

| Finding | What it decides |
| --- | --- |
| The README and the landing page say the story takes about two minutes. It shows 866 words and plays 61 s of sound: **280 s** if every word is read, at 238 words a minute. A visitor who skims needs less, but nobody had measured. | Cut the path, then keep it cut with a test |
| "Try the live demo" shows 613 words, **155 s** of reading, before its first sound. A judge with two minutes who starts there never hears Sarvam. | The call comes first |
| The last step's "Say first" ends in "The demo holds only three sentences in Odia", above a grey button that says "not in the demo" | The most important screen must work |
| In `basanti-1.m4a`, Asha asks about that very tablet from 29.9 to 34.4 s, with silence on both sides | The missing Odia sentence is already recorded, in Bulbul's voice. It costs nothing. |
| The moment that matters, from that question to "ask your doctor first", is 21 s of the 61 | Play the moment. Offer the whole call. |
| The card can only ever say **25** different first sentences, 951 characters in all | They are a closed set. Translate and check each once, not again on every tap. |
| Step 3 invites the visitor to leave a medicine out. Step 4 then says Asha will not ask about it, and step 6 still says "Forgot Amlodipine this morning". | #73 is on the path we ask judges to take |
| With two medicines due after breakfast and only Metformin answered, the day is "taken", the score is 1.0, and **no later call that day asks about the other** | #72 was scored too low |
| A dashboard hosted alone, as we advise for the demo, still offers "Get started". A judge types an email and a password and gets an error. | #24 was scored too low |
| `scripts/check_languages_live.py` made Bulbul speak one sentence in each of ten languages on 25 December, and all ten passed | "Hear it" can use a request we know works |
| The demo's card and note can be drawn and their words counted in `npm test`, without a browser (tried on both) | CI can hold the two minutes |

### Triage

The rule, as always:

> Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores multiplied are below 5, just file it as an issue and leave the code alone.

Scored again for a judge on the demo's path and a family that relies on the app. N1 to N4 are new and were seen in the browser.

| Issue | Filed | Now | Why | PR |
| --- | --- | --- | --- | --- |
| **N1** The "two-minute" story takes about 280 s | new | 9×6 | Every judge meets it, and it makes a claim of ours untrue | 3 |
| **N2** The demo's first sound comes after 613 words | new | 8×6 | It is a voice product | 3 |
| **N3** The last step cannot say its sentence, and its main button is grey | new | 9×4 | It is the last thing a judge sees | 2 |
| **N4** The first sentence is shown only in a script the family may not read | new | 5×4 | They cannot say it, so the feature stops one step short | 2 |
| #72 One medicine "taken" counts for all of them | 2×2 | 3×5 | Two medicines at one meal is ordinary. A missed tablet is charted as taken, and nobody asks again. | 1 |
| #24 A dashboard built without a server offers sign-up | 2×2 | 5×3 | It is how we tell the maintainer to host the demo | 3 |
| #73 The demo's call asks about a medicine left out | 2×2 | 4×3 | Step 3 asks the visitor to try it | 3 |
| #89 A quote cannot be read without knowing the script | 3×1 | 5×2 | Same cause as N4 | 2 |
| #81 No button to call when the history cannot be loaded | 2×2 | 2×4 | Without that button this product has no point | 1 |
| #71 The model is told a dose is known, and to ask about it | 2×2 | 2×3 | A skipped question is a dose nobody hears about | 1 |
| #75 Tonight's "taken" erases last night's "forgot" | 1×3 | 1×5 | It deletes the fact the family looks for | 1 |
| #86 A quote check cut short is waited for on every visit | 2×2 | 3×2 | PR 2 asks a question about every call, so more calls would carry the mark | 2 |
| #66 A medicine listed under two spellings | 3×1 | 3×1 | Below 5, so not worked on for itself. #72's fix has to match names, and that covers it. | 1 |

**Already fixed, to be closed with a pointer to the code:** #50 (meals not yet due are named in the prompt since `dd40cd3`; not seen live) and #20 (that list of suggested questions no longer exists).

**Below 5, so left as issues:** #45 (2×2, and after PR 2 the card no longer depends on it) · #51 (1×4) · #52 (1×2) · #57 (2×2) · #59 (3×1) · #60 (1×3) · #61 (1×3) · #62 (1×3) · #63 (1×2) · #64 (1×2) ·
#65 (1×2) · #74 (1×3) · #76 (1×3) · #77 (1×2) · #79 (2×2) · #80 (2×2) · #82 (1×3) · #83 (1×3) · #85 (2×2) · #87 (2×2, off by default) · #88 (2×2, missing tests). Issues before #45 were not scored again, except #20 and #24.

### PR 1: `fix/m4-every-dose`

One root cause behind #66, #71, #72 and #75: the app keeps *a status for the day*, but a dose is a **medicine, a meal and a day**.

1. **`refactor: a dose is a medicine, a meal and a day`**
   - A frozen `Dose(name, meal, day)` in a new `backend/app/services/doses.py`. The prompt, the scores, the merging of two calls and the card all use it. It takes in `medicine_answers.py` and the date sums in `reminders.py`.
   - After the call, code gives each answer its day, from the meal and the time of the call, and the confirmed name when exactly one is close. If two confirmed names are close, neither is matched, so #51 gets no worse.
   - **"Taken" needs an answer for every dose that was due.** A dose nobody answered for is "not known": a gap in the week, no score, and the next day's call asks once more. So does "I will take it later". (Changed by Review 9.)
   - Deleted: `last_taken_at`, `medicines_taken_at`, and the browser's own sum of which day a dose was due. The day arrives with the answer.
   - `already_known_today` names the doses answered. It can no longer say "Medicine taken" beside a request to ask.
   - *Guardrail:* the extraction request to Sarvam 105B stays the same, byte for byte (the test exists). Calls saved earlier get their day from the same function when read, so there is no migration.
   - A parent with only the tick box and no confirmed medicine works as before.
2. **`fix: the button to call never waits for the history`** (#81): the card draws without its reasons, says why, and still dials and counts.
3. **`test: prove both, and break each one`**: legs, controls, `rebuild_demo.py`, and the shared `next_call.json` cases written again.

### PR 2: `feat/m4-say-it-aloud`

**Part A: read it, hear it, say it.**

- **A closed set.** `brief.ts` may no longer write a sentence, only name one: `Reason.say` becomes the id of one of the 25. `first_sentences.json` holds each in every language: the words, the Latin letters, and the
  source (`recorded`, `sarvam`, or `checked` by a person who speaks it). The app and the demo read the same table. Where it has no entry, the app translates live, as today.
  Two of the 25 are filled from recordings already in the repo. The demo's separate list of phrases and its "only three sentences" line are deleted.
- **One component, `Spoken`,** draws every sentence in a parent's language: the script, the Latin letters, and a play button where one is allowed. "Say first", the translation card and the quotes all use it.
- **Latin letters** come from Sarvam's [Transliterate](https://docs.sarvam.ai/api-reference-docs/text/transliterate-text), the seventh product (`services/sarvam_transliterate.py`). Its documentation lists all ten languages with `en-IN` as a
  target, and shows "मैं ऑफिस जा रहा हूँ" as "main office ja raha hun", which is how people type. **Read, not tried with a key**, and the README will say so. If it fails, that line is left out.
  Under a parent's quote it is fetched when asked for. That answers #89 without the translation that #45 found uneven.
- **Hear it.** `POST /api/speech` for a signed-in family: up to 300 characters, spoken by Bulbul in the voice their parent already knows. The code is the `speak()` that passed in ten languages on 25 December, moved from the script
  into `services/speech.py` and shared by both. It counts against the daily translation allowance, and nothing is stored.
- *Guardrail:* **no quote of a parent is ever given an AI voice.** `Spoken` takes text that is `yours` or `theirs`, and the type allows a play button only for `yours`. (In the demo's recordings a computer voice plays the parent, and the page says so.)
- **In the demo:** Basanti's missed dose is said by Asha herself, 4.5 s of the recording. It names the tablet, so it stands in for the table's general sentence, labelled "Asha's own question, from this call", with our English.
  Latin letters, and a voice for Sunita's two sentences, appear after run 2; until then those lines are simply absent. The grey button becomes "This is where you ring her", with "We talked" below it.
- *Test:* for every state the demo can reach, every reason on every card has its sentence in that parent's language.

**Part B: what a call meant to her.** Under the count of your own calls, one line of hers from the week: that someone in the family rang or came, that she misses them, or something she wants them to know.

- One more question in the request that already goes to Sarvam Prism, with the same guarantee: it answers with a line number, only her lines can be chosen, and the quote is read from the transcript.
- We never write "because you called". The card gives the day and her sentence, and nothing else.
- In the demo it is Sunita, two days ago, recorded: *"I am very happy today. My granddaughter phoned this morning."* The line is picked by hand and says so until run 1.
- #86 is fixed here: a mark older than ten minutes reads as "not checked". The privacy page says that every completed call is sent, not only those with a worry.

### PR 3: `feat/m4-two-minutes`

The landing page's hero is step 1, so the first sound is one tap from anywhere.

| Step | The judge does | Words, at most | Sound | Source |
| --- | --- | --- | --- | --- |
| 1. The moment | Presses play. Asha asks for the tablet by name, Basanti forgot it and will take it now, Asha says to ask the doctor first. | 40 | 21 s | Recorded |
| 2. How did she know? | Goes back a day: the paper beside what was read. Changes a time, sees at once what Asha will ask, and confirms. | 110 | | Recorded and computed |
| 3. What reached Ananya | Reads the note in any of 11 languages | 70 | | Recorded |
| 4. Your turn | Hears the sentence, says it, presses "We talked", and sees the week move | 100 | 4.5 s | Recorded and computed |

That is 320 words and 26 s of sound: **about 106 s**. "Play the whole call" and "Go to the dashboard" are always in reach.

- **Inside the call** (`components/demo/InsideTheCall.tsx`): while the sound plays, a timeline shows who is at work. Basanti speaks and Saaras writes. A pause, measured on the recording at 1.5 s, while Sarvam 105B decides and the sentence check
  passes. Then Bulbul speaks. When her sentence ends, "Amlodipine, this morning: forgot" drops into the note. The spans come from the recording, and the verdicts from the real check, through `build_demo_trace.py --check`.
- **"What if it says the wrong thing?"** One tap swaps Asha's reply for a real slip in Odia from another recorded test call, "Yes, take the medicine now". The check stops it and the fixed line takes its place. Text only: nothing is given a voice it did not have.
- Those two replace two walls of text, "How it works" and "Slips we caught". The requests, the failures and the links to the code stay, folded, under "For engineers".
- *Guardrail, in CI:* a test draws every step, counts its words and adds the sound. It fails above **120 s**, or when more than **40 words** come before the first play button. The README quotes the number it prints.
- **#73:** one function decides whether the visitor's confirmation fits the recording, for the story and the dashboard. When it does not, step 4 says so and offers "use both, as recorded", instead of blaming a tablet they left out.
- **#24:** a build without a server address says "Run your own copy" where it now says "Sign in" and "Get started". There is no form that cannot work. "Try the live demo" becomes "Try the demo", because the calls are recorded.
- **Deleted:** the steps "A clue" and "What Asha will be told", the three call times, and the landing page's separate "Hear a call".
- The README opens on the new last step, with new pictures and the measured time.

| Also considered | Why not |
| --- | --- |
| Let a judge be rung by Asha | The best demo there is, and about ₹10 a call on 480 credits, open to anyone. Run 3 puts one real call in the video instead. |
| Judge the visitor's own pronunciation with Saaras | A live call for each try, and marking someone's mother tongue is unkind |
| Messages from you to the next call | Still the best idea for later. It changes the live prompt, which cannot be tested without credits. |
| Mood on days you rang against days you did not | A few days prove nothing. Her own sentence is stronger, and true. |

### Legs and negative controls

| PR | Legs | Each control breaks one rule; its leg must fail |
| --- | --- | --- |
| 1 | `api-dose-answers` (new), `voice-call-plan`, `ui-care-brief` | An unanswered dose counts as taken · tonight's tablet erases last night's · a dose is both known and asked about · two close names are matched · the call button waits for the history |
| 2 | `api-speech` (new), `ui-languages-and-translate`, `ui-care-brief`, `api-note-evidence` | A parent's quote gets a play button · a card names a sentence that is not in the table · speech is not counted · failed Latin letters hide the sentence · Asha's line is shown as hers · an old mark keeps the page waiting |
| 3 | `ui-judge-demo` | A step grows past the budget · the paper comes before the first sound · the timeline's verdict differs from the check · a medicine left out is still "forgotten" · a dashboard without a server offers sign-up |

That takes the controls from 64 to 80. The budget test runs in CI as well. Each PR runs the backend tests on SQLite and on the D1 stand-in, the frontend checks, `verify.py run`, all controls and the safety scan, on the clean commit.

**Review.** A fresh reviewer, in `docs/REVIEW.md`, with M3's four questions and one more: *with a stopwatch and the sound on, what did you remember after two minutes?* If the answer is not the sentence, PR 3 is not done.

### Runs for the maintainer

None is needed for a PR to merge. Prices were read in Sarvam's documentation on 26 December: ₹2 for 1,000 characters of translation, transliteration or Bulbul v4 Flash, before tax. The order is by what each is worth.

| Run | Shows | About |
| --- | --- | --- |
| 1. `check_decisions_live.py --save-quotes`, now, and again after PR 2 for Part B's line | Turns "not yet tried live" into a result, and "picked by hand" into the model's own choice | ₹1 each |
| 2. `build_first_sentences.py --demo` (written in PR 2) | Latin letters for the demo's sentences and quotes, and Sunita's two sentences spoken | ₹2 |
| 3. One real phone call, filmed | The thing itself, for the video | ₹10 and the phone line |
| 4. `build_first_sentences.py`, all 25 in ten languages | Every first sentence at once, with nothing to translate on the tap. A speaker of each language can then check the table. | ₹40 |
| 5. Record Sunita's first call again | The dashboard's first call, without its two slips | ₹10 |

Together about ₹65, so well inside 480 if a credit is ₹1.

**The video, 90 seconds:** a phone rings and Asha speaks (15 s) · Basanti's moment with the timeline (25 s) · the paper, and one tap to confirm (15 s) · the card, and you saying the sentence aloud (20 s) · you ring, and the count moves (15 s).

**Points only the maintainer can collect.** By the public page, read on 26 December: each track has one winner, the leaderboard is 10% of the score, and ties go to whoever posted first. A live link, a video, each day with a commit, each product and each
language count. Only two values are given: the feedback form, 10 once, and posts, 4 each for up to 5 a day. The final form is announced on Discord.

### Order, and what to cut

Building ends at midnight IST between 29 and 30 December. PR 1, then PR 2, then PR 3. The code freezes on the evening of the 28th. The 29th is for the runs, the deploy, the video and the submission.

PR 1 goes first because it is small and `main` can call a missed tablet "taken" today. **PR 3 is worth the most to judges, so it does not wait:** if PR 2 is not merged by noon on the 28th, PR 3 starts from `main` and takes only Basanti's recorded sentence with it.

If time runs short, cut in this order: Part B, "What if it says the wrong thing?", Latin letters under quotes, the new hero. Never cut `Dose`, the four steps, the budget test, or a last step that speaks.

### Public-safety checklist

- [ ] No key, account, database or agent ID, hosting address or real phone number in any file, fixture, picture or commit message
- [ ] Nothing new in the demo that is not recorded, computed, or marked as ours
- [ ] Transliterate and Prism are called "not yet tried live" until a run says otherwise
- [ ] The privacy page covers the text sent to be spoken, the text sent for Latin letters, and Part B's question
- [ ] No claim of users, customers or results. "Many children do not read the script" is our own judgement, and is never shown as a statistic.
- [ ] The scan passes on every commit

### Done when

- With the API stopped, a new visitor hears Asha within 40 words, finishes the story inside the tested 120 s, and has heard an Odia sentence that they can repeat. On a phone, by touch or keyboard.
- No screen on that path says "not in the demo", shows a grey main button, or contradicts what the visitor confirmed.
- With two medicines due and one answered, the day is not "taken", and the next call asks about the other.
- Every sentence in a parent's language comes from `Spoken`, and no parent's quote can be given a voice.
- All 13 rows of the triage table are fixed, each with a test that fails without its fix. CI is green, all 80 controls fail where they should, and **no agent has made a Sarvam call**.

### Decisions for the maintainer

Work can start on the defaults.

1. **Start the demo with the call,** before the visitor has confirmed the paper? *Default: yes,* framed as "how did she know?". The dashboard still hides that call until they confirm, so #56 stays fixed.
2. **A seventh product, built from the documentation?** *Default: yes.* It fails to nothing, and run 2 settles it for about ₹2.
3. **May the 25 sentences ship before a fluent speaker has read them?** *Default: yes, marked as Sarvam's.* Odia and Hindi first, if anyone can read them.
4. **Part B?** *Default: yes,* and the first thing to cut.
5. **Close #50 and #20 with PR 1?** *Default: yes.*

**Not in this milestone:** live calls from the demo, changes to the live prompt other than the known doses, playing back a parent's voice, medicine advice of any kind.

## M3: The note that makes you call

**Status: shipped.** All three PRs are on `main` at `5384d74`: [#70](https://github.com/subhav13/NamasteParent/pull/70), [#78](https://github.com/subhav13/NamasteParent/pull/78) and
[#84](https://github.com/subhav13/NamasteParent/pull/84), after Reviews 6 to 8. What follows is the plan as approved. No result of the runs for the maintainer is in the repo yet, so the Decisions API still counts as not tried live
and part 2 of PR 3 stays off. M4 found that the story takes longer than the two minutes promised here.

**Goal:** a judge opens the demo and, inside two minutes, hears a parent forget a medicine, reads it in their own language, and knows exactly what to say when
they ring home. The same screens work for a real family.

**The idea to be remembered by.** Our track is *Call Family More*, a New Year's resolution. An AI that talks to your parent could easily end up doing it **instead of** you.
This one exists to make you ring, says what to ask, and then counts **your** calls, not its own. Today nothing in the app knows whether you ever called. M3 closes that loop.

| Judges' question | What M3 adds |
| --- | --- |
| Does it work? | A guided story from paper prescription to phone call, on real recorded calls, with the API switched off. No contradictions left in it. |
| Sarvam depth | A sixth product with a job no other part can do: a second model that finds the parent's own words behind each worry, and checks what is said about medicines |
| Usefulness | One card: call her about this, here is why, here is the first sentence in her language. A seven-day view. A note to send to your sister. |
| Originality | It measures the resolution itself: "You talked on 2 of 3 days this week" |
| Polish | Captions on every call, one tap between 11 reading languages, and real slips shown next to the code that now stops them |

### Rules for all of M3

- **No live Sarvam call, by anyone but the maintainer.** 480 credits are left. Agents never run `scripts/check_*_live.py` or call Sarvam in any other way.
  Everything is built and proved with the local stand-ins and with material recorded on 25 December. What only a live run can show is listed under "Runs for the maintainer".
- One branch and one PR for each part, from `origin/main`, with all six CI checks green. Nothing goes straight to `main`. No deploys.
- **Everything on a demo screen has a named source:** recorded from Sarvam, computed by our code, or marked by hand. "How this was made" says which. Nothing
  written by us is ever shown as Sarvam's output.
- Prevent the mistake, do not patch the case: each fix below removes the second source of truth, or makes the wrong state impossible to write, and has a negative control.

### What planning found

Tried on 26 December, offline, on recordings and files we already have:

| Finding | What it decides |
| --- | --- |
| A rough phrase check caught **28 of 34** recorded replies that agreed to "I'll take it now" (Hindi, Tamil, Odia). On 266 ordinary replies it stopped one, and that one was a real slip. The phrases were written from the same replies, so the figure flatters them. | #53 can be fixed in code, before the words are spoken, and measured for free. No more prompt wording: four others were tried live and none was clearly better. |
| There are no recorded slips in the other seven languages, so a phrase list for them cannot be measured | This is the gap the sixth product fills |
| Silence alone splits each of the three demo recordings into exactly its 9 turns | Captions in step with the voice cost nothing |
| The parent's English lines are in `scripts/demo_people.json`. Only the companion's 5 lines per call need an English caption. | We write those, and say so |
| All 8 demo notes are recorded in all ten languages, and two of the three ready sentences are exactly what Sunita's card needs: her knee on the stairs, and her evening medicine | Instant switching and "say it in her language" need no new translation |
| By our own rules, a medicine confirmed **today** is not asked about for last night. Basanti's recorded call does ask about last night. | The demo must date her confirmation to the day before that call, or #56 comes back in another form |
| The SDK speaks a finished sentence as it is given (`AggregatedTextFrame`), without splitting it again | A check between the model and the voice adds no second wait |

Two defects nobody had filed, both visible in the demo today:

- **N1.** At 10:30 AM Sunita "skipped lunch", which lowers her score and warns the family. Another morning's note lists a tablet as her *dinner*. The model filled in meals that had not happened.
- **N2.** A dose the parent says they **forgot** is stored as "pending", so the Medicines chart leaves that day blank. The one day that matters is the one not drawn.

### The bugs, scored again

All nine scored below 5 when they were filed. They are scored here for a judge who follows the demo and a family that relies on the app. #35 still falls short: it is included
because #37's fix covers it. The rule stays the one at the end of this file.

| Issue | Filed | Now | Why it moved |
| --- | --- | --- | --- |
| #56 The demo's call asks about a sample nobody has confirmed | 4×1 | 9×2 | It contradicts our main safety claim, on the path we ask every judge to take |
| #67 "Take the next one only after asking the doctor" | 1×4 | 8×3 | It is in the first call judges hear. Not on the request's list; the fix for #53 covers it |
| **N1** Meals that have not happened yet are skipped or eaten | new | 4×4 | A false warning to the family, in 2 of 8 demo calls |
| **N2** A forgotten dose is missing from the chart | new | 5×3 | The family looks for exactly that day |
| #53 The companion agrees to "I'll take it now" | 1×4 | 2×7 | Rare, but the worst sentence this product can say |
| #54 Confirmed medicines leave the Medicines chart hidden | 4×1 | 5×2 | Anyone who confirms without the older tick box |
| #50 It asks about a meal that is not due | 3×1 | 4×2 | It led to the false "skipped lunch" |
| #55 A lab report with no next visit cannot be finished | 4×1 | 4×2 | The form asks for something it does not offer |
| #37 The dashboard stops looking before the translation arrives | 3×1 | 4×2 | Reading in your language is a headline claim |
| #58 A morning "taken" stops the evening question | 2×2 | 2×3 | A missed evening dose goes unnoticed |
| #49 It says aloud that it is "noting" an answer | 4×1 | 5×1 | A third of calls, and any video of one |
| #35 The parent card stays in English after a translation | 2×1 | 3×1 | Still below 5; fixed along with #37 |

### PR 1: `fix/m3-true-and-safe`

1. **`refactor: decide in one place what a call asks about`** (#50, #58, N1, N2)
   - New `backend/app/services/call_plan.py`: one `MEALS` table (when each meal is possible, and when it is due) and a frozen `CallPlan` (topics, meals not due yet,
     medicines, visit). `prompts.py` only puts it into words. `MEAL_TIMES` in `prompts.py` and `_DUE_HOUR` in `metrics_service.py` are deleted.
   - The prompt names what **not** to ask: "Not yet time for: lunch, dinner."
   - "Taken" covers only doses due **before the call that said so**. `agent.py` loads that call's time; `reminders.medicines_due` takes it as its lower limit.
   - After extraction, a meal that was not yet due cannot be "skipped", and one that was not yet possible cannot be "eaten", judged by the time of the call. Breakfast at 9:45 stays.
   - `to_report` keeps the answers it now throws away, as `medicine_answers: [{name, dose, answer}]`. A forgotten dose scores 0, or 0.5 if another was taken.
   - *Guardrail:* the extraction request to Sarvam 105B must not change, because its field order was tuned live. A test compares it byte for byte with a saved copy.
2. **`fix: check every sentence before it is spoken`** (#49, #53, #67)
   - New `backend/app/voice/spoken_guard.py`, one processor between the model and the voice in `sarvam_bot.py`. A pure function decides on each sentence: say it, drop it or replace it.
     The voice, the transcript, the model's own memory and `session.last_assistant_text` (which `end_call` reads) all get the result, so they cannot disagree.
   - "I am noting that" is dropped. "Take it now", "skip it" and "wait with your next one" become a fixed line, once per turn, in `spoken.py` for each language: *please ask your doctor
     or pharmacist about the one you missed, and take the others as they told you.* "Ask first, then take it" is what we want, and passes. So do questions. If nothing is left
     to say, a short "all right" is said: never silence.
   - Phrases are data, by language. A language without its phrases fails a test, not a call.
   - New `backend/tests/fixtures/spoken_replies.json`: the 360 recorded replies, labelled by hand. The parents are invented. Phrases are written from one half and measured on the other.
     *Bar, on the unseen half:* at least 90% of the dose slips in Hindi, Tamil and Odia, and **no** false stop among the replies labelled fine. The test prints both numbers, and the README quotes them.
     The other seven languages have only our own examples, and the README says that too.
   - It cannot cover `VOICE_PROVIDER=gemini_live`, where the model produces the sound itself. The README says so.
3. **`fix: a confirmed medicine counts everywhere`** (#54, #55)
   - Never stored twice: the query that reads a parent also reports whether a confirmed medicine is running (`medicines_confirmed`). One helper, `takes_medicines(parent)`, serves the prompt, the
     scores and the API. The chart also appears whenever there is a medicine score to draw. Confirming refreshes the parent without a reload.
   - A lab report can be kept with nothing to remind about: button "Keep this report". `PrescriptionConfirm` in `schemas.py` and the `DocumentConfirmation` type allow an empty list for a lab report only.
4. **`fix: a translation appears without a reload`** (#35, #37)
   - `useCallLogs.ts` keeps asking after "completed" while the newest note still lacks your reading language, for at most a minute. A translation made by hand goes into the same list, and
     the parent card reads from it. One copy, so two cards cannot differ.
5. **`fix: the demo tells its story in order`** (#56)
   - A recorded call can name the document it `needs`. Until Basanti's prescription is confirmed, her newest call is yesterday's, in which she really says the doctor gave her new medicine.
     Confirming it brings the call that asks about both by name. The confirmation is dated to the day of yesterday's call, so the real rules ask about last night's dose too.
   - New `scripts/rebuild_demo.py`: runs the app's own rules again over the recorded answers. No model, no network. With `--check` it runs in `pytest`, so the demo can never show results the app would not give.
     Sunita's forgotten dose is marked by hand from her transcript, and labelled so.
6. **`test: prove the fixes, and break each one`**: the legs and controls below, and the README's known limits.

### PR 2: `feat/m3-call-about-this`

**Part A: what to call about.** One pure module, `frontend/src/lib/brief.ts`, works on answers already saved. No model, no new request, no credit. The demo and the app run the same code.

- **"Call Sunita about this"** (`components/brief/CallAboutThis.tsx`) replaces the status card and the "Something to ask" list. At most three reasons, in this order: urgent words (with 112), a missed
  dose, the same worry on **two or more different days** out of seven, a new worry, a visit within three days, skipped meals, low mood. On a good day: something nice she mentioned.
- Worries are grouped by a short list of topics (knee, back, head, stomach, chest, breathing, dizziness, fall, fever, sleep, tired, sad or lonely). Anything else stands alone, in its own words.
- Each reason carries the days it comes from. The type has no way to write one without them. The first sentence to say comes with it, translated through the existing `/api/translate` when tapped.
- **Seven days at a glance** (`WeekGrid.tsx`): mood, meals, medicines and sleep by day, as words and colour. "Not asked", "no call" and "missed" are three different things, and a gap is never good news.
  "Taken on 3 of the 4 days we asked", never a bare percentage.
- *Expected on the demo data, and tested:* Sunita: "Knee pain, two days running; stairs are now difficult" and "Forgot her blood pressure tablet after dinner last night". Basanti, once confirmed:
  "Forgot Amlodipine this morning". Meenakshi: nothing worrying, and the concert with her sister.

**Part B: the resolution, counted.**

- After you ring from the card, it asks "Did you talk?". A new table `family_calls` has the **primary key (parent, day)**, so pressing twice, or a repeated request, cannot count twice.
- `GET /api/parents/{id}/family-calls`, and `PUT` or `DELETE` with `/{day}`, in a new router with the same ownership check as the rest. The goal is `parents.weekly_call_goal`, 3 by default, added through `ADDED_COLUMNS`.
- The card shows "You talked on 2 of 3 days this week", and marks a reason as talked about. The companion's calls are never added to it.

**Part C: a note for the family** (`CareNote.tsx`). One button builds a short text: the reasons, the week, the next visit, and "written by an AI from check-in calls; it can be wrong". You see all of it before the device's
share sheet or "Copy". No phone number, no medicine strength, no transcript. The notes in it are in your reading language where a translation is saved.

**Part D: Judge Demo 2.0.** `/demo` becomes a story in six steps, with "Go to the dashboard" always in reach. Basanti's calls are in Odia, and every step is recorded or computed:

| Step | The judge does | Source |
| --- | --- | --- |
| 1. A clue | Reads yesterday's call: the doctor gave her a new medicine. The story's clock starts here, so steps 2 and 3 are still yesterday. | Recorded |
| 2. The paper | Sees the prescription beside what Document AI read, with its unsure field marked | Recorded |
| 3. You decide | Switches medicines and times on or off, and confirms | The app's own form |
| 4. What Asha will be told | Watches the next day's instructions change at once, for a call at 9:45, 14:30 or 21:30 | Computed |
| 5. The call | Hears it, with captions in step. She forgot one and says she will take it now. Asha says to ask the doctor first. | Recorded |
| 6. Your turn | Reads the note in any of 11 languages, then sees "Call Basanti about this" and the note for the family | Recorded and computed |

- Step 4 uses `frontend/src/lib/nextCall.ts`, a small copy of `CallPlan`. *Guardrail:* `backend/tests/fixtures/next_call.json` holds about 40 cases written by the Python code. Both test suites must match it,
  so the browser cannot show a plan the server would not make.
- Step 5 cannot be reached unconfirmed: the story is a typed state machine (`lib/demo/story.ts`). If the judge confirmed something else, it says "this recording was made with both medicines confirmed".
- A language bar on every demo screen switches all notes at once. Labels stay in English unless the maintainer does run 4.
- **How it works** (`components/demo/Pipeline.tsx`): for Basanti's call, each Sarvam product with what went in, what came out, the measured wait where we have one (her four replies took 1.4 to 1.9 s), what happens
  when it fails, and a link to the code. `scripts/build_demo_trace.py` captures the requests our code really sends to the stand-ins, without the key. `--check` runs in `pytest`.
- **Slips we caught:** real sentences from recorded calls, and what the parent would hear today. Sunita's own first call has two. We show our mistakes, because the check is the point.
- The landing page plays a call with captions in one click. Audio loads only then, and stays under 2 MB in all.

**Part E: README and landing page** rewritten around the loop, with new pictures and a checked setup from a fresh clone.

### PR 3: `feat/m3-second-opinion`, the sixth Sarvam product

**Verdict: worth it, and not only for the 5 points.** Sarvam's [Decisions API](https://docs.sarvam.ai/api/token-factory/decisions-api) with `sarvam-prism` answers a yes/no or multiple-choice question with a probability, and writes no text.
That fits two gaps nothing else here closes:

1. **"In her own words."** After a call, each worry in the note is a multiple-choice question: which of the parent's lines says this, or none? A confident answer puts her sentence under the worry, in her language.
   "None" means the note may have made it up, and the family is told "we could not find this in her words". Nobody waits for it, and it costs one or two paise a call.
2. **A second opinion on medicines,** in all ten languages. Before a sentence about medicines is spoken, Prism is asked whether it tells the parent to take, skip or delay a dose. It can only add a stop to PR 1's
   check, never remove one. With no answer in 0.4 seconds, PR 1's verdict stands.

Checked in the documentation on 26 December, **not tried with a key:** `POST https://api.sarvam.ai/v2/systemone`; `model`, `state`, `questions`; types `noul` (a probability of yes), `choice` (2 to 255 options, with
`confidence`) and `score`; ₹4 per million input tokens, output free; 120 requests a minute. No latency is stated. Sarvam says that at a 0.9 threshold only about 38% of answers in Indian languages are confident
enough, so our thresholds must come from measuring.

- New `backend/app/services/decisions.py` (`httpx`, the existing key header, one short timeout, no retry) and `evidence.py`; `SARVAM_DECISION_MODEL` in `config.py`. Results sit in the call's `extracted_data`, so there is no migration.
- *Guardrail:* the quote is looked up by line number in the saved transcript, among the parent's lines only. The model's answer is never shown as text, so an invented quote cannot exist.
- Any failure leaves the app exactly as it is after PR 2. A stand-in server covers slow, refused, malformed and unsure answers.
- New opt-in `scripts/check_decisions_live.py`: the 360 labelled replies and the demo's worries. Prints what was caught, false stops and waiting time by language, and can save the demo's quotes.
- **Shipping rule:** part 1 is on by default. Part 2 stays **off** until that run shows at least 90% caught, at most 2% false stops, and 9 of 10 answers within 0.4 seconds. The README reports the result either way.
  Until then the demo's quotes are marked by hand and labelled so, and the README says "built to the documentation, not yet tried live".

| Also considered | Why not now |
| --- | --- |
| Voice note to Asha with Dictate (`/v2/dictate`, ₹0.50 a minute) | The best idea for after the hackathon: "ask her if the physio came". Its value is the question reaching the call, which changes the live prompt, and that cannot be tested without credits. |
| Transliteration of names for the greeting | Cheap and real, but we cannot hear whether it sounds better without a live test |
| Language detection in the translate box | A drop-down already does it. Counting points, not helping anyone. |
| Voice cloning | A parent must never think a machine is their child |

### Legs and negative controls

| PR | New or extended legs | Each control breaks one rule; its leg must fail |
| --- | --- | --- |
| 1 | `voice-call-plan` (new), `voice-spoken-guard` (new), `voice-medicine-reminders`, `ui-prescription`, `ui-languages-and-translate`, `ui-judge-demo` | A later dose is not asked about · a meal not yet due is named as due · lunch is "skipped" at 10:30 · the guard is taken out of the pipeline · a dropped sentence leaves silence · a confirmed medicine does not count · the dashboard stops at "completed" · the demo plays a call before its prescription is confirmed |
| 2 | `ui-care-brief` (new), `api-family-calls` (new), `api-older-database-upgrade`, `ui-judge-demo` | One day's worry is called recurring · a day without a call looks fine · talking twice in a day counts twice · another family's calls can be read · the family note holds the phone number · the browser's plan differs from the server's |
| 3 | `api-note-evidence` (new), `voice-spoken-guard` | An unsure answer is shown as a quote · the companion's line is quoted as the parent's · a slow second check holds up the reply |

That takes the controls from 20 to 37. Each PR runs the backend tests on SQLite and on the D1 stand-in, the frontend checks, `verify.py run`, all controls and `public_safety_scan.py`, on the clean commit.

### Review standard for every PR

A fresh reviewer tries to break it, and reports in `docs/REVIEW.md` using the review rule. Beyond correctness, they answer:

1. Follow the story as a first-time judge, on a phone and by keyboard. Where did you hesitate?
2. Pick any claim on the screen or in the README. Can you find its source in two minutes?
3. Can the parent now hear, or the family now read, something false or unsafe that they could not before?
4. What can be deleted?

### Runs for the maintainer

All optional: each PR is complete without them. Estimates use the published prices of 26 December. Together they are about ₹80, so well inside 480 if a credit is ₹1.

| Run | Shows | About |
| --- | --- | --- |
| 1. `check_decisions_live.py`, after PR 3 | Whether part 2 can be turned on, and real quotes for the demo | ₹1 |
| 2. Record Sunita's first call again, after PR 1 | The first call judges hear, without its two slips | ₹10 |
| 3. `check_calls_live.py` in ten languages, after PR 1 | That the new prompt and the guard hold in whole calls | ₹35 |
| 4. Translate about 25 card labels into ten languages (script in PR 2) | The card itself in the reader's language | ₹20 |
| 5. One real phone call, for the video | The thing itself | ₹10 and the phone line |

### Not code, and worth more than any commit

The leaderboard has no maximum. By its page: the feedback form is 10 points and up to 5 posts a day are 4 points each. By our earlier reading of it, a live link and a demo video are 10 each, and a sixth product is 5.
These are the maintainer's: deploy the frontend (the demo needs no backend), record the video, send the form, post daily. With D1, run `python -m app.migrate` before the new backend starts.

### Order, and what to cut

Building ends at midnight IST between 29 and 30 December. PR 1 comes first, then PR 2, then PR 3. The code freezes on the evening of the 28th. The 29th is for the runs, the deploy, the video and the submission, with fixes only.

If time runs short, cut in this order: PR 3 part 2, all of PR 3, the "How it works" screen, Part C, the weekly goal (keep the count). Never cut PR 1, the card, or story steps 3 to 6.

### Public-safety checklist

- [ ] No key, account, database or agent ID, hosting address or real phone number in any file, fixture, screenshot or commit message
- [ ] The labelled replies come only from calls with invented parents. No real person's words are ever committed.
- [ ] The trace keeps request bodies only: no headers, no key
- [ ] No claim of users, customers or results we did not measure. Demo family calls are part of the invented story, and it says so.
- [ ] No employer or private project name. The scan passes on every commit.
- [ ] The privacy page says that the parent's words are also sent to Sarvam's Decisions API (PR 3)

### Done when

- With the API stopped, a new visitor hears a captioned call one click from the landing page, and finishes the story in about two minutes, on a phone, by touch or keyboard.
- Changing a medicine in step 3 changes step 4 at once, exactly as the server would (all shared cases match).
- All twelve bugs above are fixed, and each has a test that fails without its fix.
- On the labelled replies the guard meets its bar, and the README gives the numbers.
- Sunita's card names her knee and her tablet, with a first sentence in any of ten languages. Pressing "We talked" moves the week's count by one, however often it is pressed.
- An M2.5 database gains the table and the column and keeps every row, on SQLite and on the D1 stand-in.
- CI is green on every PR, all legs and all 37 controls pass, and **no agent has made a Sarvam call**.

### Decisions for the maintainer

Work can start on the defaults.

1. **Include PR 3?** *Default: yes.* It fails safely, and one ₹1 run settles what is still unknown.
2. **Should `/demo` open the story instead of the dashboard?** *Default: yes,* with the dashboard one tap away at every step.
3. **Show our recorded slips to judges?** *Default: yes.* It is the most convincing evidence that the check is real.
4. **May the fixed medicine line ship as a draft** in ten languages, unchecked by fluent speakers, as the greetings did? *Default: yes, and the README says so.* Hindi, Tamil and Odia should be read by someone first if at all possible.
5. **Weekly goal.** *Default: 3 days,* and the family can change it.

**Not in this milestone:** live calls from the demo, questions from the family for the next call, telling the parent that you called, medicine advice of any kind, scores or graphs for doctors.

## M2.5: Prescriptions, a demo for judges, and the README

**Status: built and merged in PR #48,** on top of PR #44. All five defaults under "Decisions for the maintainer" were accepted. What was measured is in the README;
the text below is the plan as approved, so where the two differ the README is right.

**Goal:** a judge sees the whole product in 30 seconds without an account, and a family can photograph a prescription so that the
companion asks about the right medicines at the right time.

**Why now** (from the [hackathon page](https://sarvam.ai/year-end-hackathon) and its [FAQ](https://sarvam.ai/year-end-hackathon/faq),
25 December 2026):

- Building ends at **midnight IST between 29 and 30 December**, so 29 December is the last full day.
- The leaderboard is 10% of the score. A fifth product that "a feature in your code really uses" adds 5 points; a live link "that
  anyone can open and use" adds 10; a README with clear setup steps adds 5.
- Judges review every submission for the other 90%. The page's five questions, each 0 to 10, are our targets:

| Question | What M2.5 does for it |
| --- | --- |
| Does it work? | The demo opens at once and shows the main feature from start to finish |
| Sarvam depth | Five products in one loop: Document AI feeds the call, and the call feeds the note |
| Usefulness | "Did she take her medicine?" is answered from the actual prescription |
| Originality | A paper prescription becomes a gentle question in the parent's own language |
| Polish | README, diagram, measured numbers, demo |

### What Sarvam's documentation says about Document AI

Checked on 25 December 2026 in the [guides](https://docs.sarvam.ai/doc-ai/extract/overview) and the
[OpenAPI file](https://docs.sarvam.ai/openapi/apis.json). **Nothing here has been tried with a real key.** Commit 3 starts with that.

| Fact | What it means for us |
| --- | --- |
| `POST https://api.sarvam.ai/doc-ai/v1/job/extract`, multipart: `file`, `schema` (a JSON **string**), `language`, `mode`, `instructions`. Answers 201 with `job_id`. | One request submits the document. The older `/doc-digitization/job/v1` is deprecated and is not used. |
| `GET /doc-ai/v1/job/{job_id}/status` until `completed`, `partially_completed`, `failed` or `rejected`; then `GET .../results` | It is a job, not a reply. Asking for results early is a 409. |
| `result` has the shape of our schema. `annotations` mirrors it with `confidence` (0 to 1). A field that is not on the page is `null`, not guessed. | Uncertain values can be marked for the family |
| Only `type`, `properties`, `items`, `description` and `enum`; no `$ref`. `enum` is not enforced inside a list. | The schema is written by hand. Pydantic's has `$ref`. We check values inside lists ourselves. |
| `language` defaults to Indic; English documents need `en-IN`. Odia is `od-IN` here. | The family picks the paper's language, with English first |
| Only `api-subscription-key` is accepted. A bad key is **401**, not 403 as elsewhere. | It must never reach the dashboard as a 401, which signs people out |
| ₹1.00 a page in `basic` mode, ₹2.50 in `advanced`; up to 500 pages a request; 30 jobs a minute | One upload could cost ₹500. Pages are counted before sending. |
| `Idempotency-Key` returns the first job for a repeated request | A lost answer can be retried without paying twice |
| Documents are kept **45 days** on the [retention page](https://docs.sarvam.ai/doc-ai/resources/data-retention), 8 days on the [limits page](https://docs.sarvam.ai/doc-ai/api/document-intelligence/languages-formats-limits). No delete endpoint is listed. | We tell the family "up to 45 days" **before** they upload |
| Handwriting is a setting (`content_type`) of Parse, and Extract has none | The main risk: many prescriptions are handwritten. See the decision rule in commit 3. |

We call it with `httpx`, like our other Sarvam code. The voice SDK pins `sarvamai` 0.1.21, which has no Document AI.

### Part 1: Prescriptions

**The flow.** On a parent's page the family chooses "Add a prescription" or "Add a lab report", ticks that the parent agrees, and picks a photo
or PDF. The backend sends it to Sarvam and shows what was read, with uncertain values marked. The family corrects it and presses
**Confirm**. Only then can a call mention it.

**Nothing unconfirmed is ever spoken.** A misread medicine is the worst thing this feature could do, so the confirm step is a rule in
the database query, not only in the screen.

| Read from a prescription | Read from a lab report |
| --- | --- |
| `medicines[]`: name, strength, frequency as printed (`1-0-1`, `BD`), food relation, duration. Follow-up date and note. | `tests[]`: name, value, unit, printed range, printed flag. Follow-up date and note. |

- **Never requested:** the patient's or doctor's name, address, registration number or diagnosis. They are not in the schema, so they are never stored.
- **Two schemas**, because Sarvam's guide warns that one schema for two kinds of document mixes their fields.
- **Times are worked out by our code**, not a model: `1-0-1`, OD, BD, TDS, QID, HS, AC and PC map to before or after breakfast, lunch and
  dinner, or bedtime. Anything else is left empty for the family to choose. "SOS" (when needed) is never asked about.
- **Dates** such as 03/10/2026 are read day first, and the family sees them written out.
- **Lab values are shown, never interpreted, and never put in a call.** Only a confirmed follow-up date is.

**In the call.** The prompt gains one line in the family data block, for example `medicines_to_ask_about: Metformin (last night, after dinner);
Amlodipine (this morning, after breakfast)`, cleaned like every other family text.

- It lists only doses whose time has passed since 14 hours before the call (24 hours since Review 5, so that no dose is missed). The default call is at 9 AM, so without looking back to the
  evening before, a dinner medicine would never be asked about.
- The companion asks whether a medicine was taken. It never says to take one, how much, or what it is for. The strength is not given to it.
- A follow-up is mentioned from three days before its date.
- Confirmed names are also given to the check-in note as known medicines. Otherwise each one would be listed as a worry, under a rule already in that prompt.

**Storage.** Two new tables and a counter. `CREATE TABLE IF NOT EXISTS` adds them to existing databases, so no column upgrade is needed; D1
still needs `python -m app.migrate` before the new version starts.

```sql
CREATE TABLE IF NOT EXISTS prescriptions (
    id         TEXT PRIMARY KEY NOT NULL,
    parent_id  TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('prescription', 'lab_report')),
    status     TEXT NOT NULL CHECK (status IN ('reading', 'review', 'confirmed', 'failed')),
    job_id     TEXT,                                  -- Sarvam's, to ask how it is going
    draft      TEXT CHECK (json_valid(draft)),        -- what was read; never used in a call
    created_at TEXT NOT NULL CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00')
) STRICT;
CREATE INDEX IF NOT EXISTS idx_prescriptions_parent ON prescriptions (parent_id, created_at DESC);

-- Written only when a family member confirms. The only medicines a call can mention.
CREATE TABLE IF NOT EXISTS care_reminders (
    id              TEXT PRIMARY KEY NOT NULL,
    parent_id       TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    prescription_id TEXT NOT NULL REFERENCES prescriptions (id) ON DELETE CASCADE,
    kind            TEXT NOT NULL CHECK (kind IN ('medicine', 'follow_up')),
    title           TEXT NOT NULL,                    -- the medicine, or what to follow up
    strength        TEXT NOT NULL DEFAULT '',         -- shown to the family, not said in a call
    slots           TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(slots)),  -- ["after_dinner"]
    starts_on       TEXT NOT NULL CHECK (starts_on GLOB '????-??-??'),
    ends_on         TEXT CHECK (ends_on GLOB '????-??-??')  -- NULL: until removed; a follow-up's date
) STRICT;
CREATE INDEX IF NOT EXISTS idx_care_reminders_parent ON care_reminders (parent_id);

CREATE TABLE IF NOT EXISTS document_usage (           -- the daily limit, like translation_usage
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day     TEXT NOT NULL CHECK (day GLOB '????-??-??'),
    pages   INTEGER NOT NULL,
    PRIMARY KEY (user_id, day)
) STRICT;
```

The document itself is never written to our database or disk. Its file name is never sent to us or to Sarvam.

**API.** All need a sign-in and check that the parent is the caller's, with the same answers as today's parent endpoints. A prescription of another parent is 404.

| Endpoint | Behaviour |
| --- | --- |
| `POST /api/parents/{id}/prescriptions?kind=&language=` | The body is the file, with its `Content-Type`. Checks, submits, and returns 202 `{id, kind, status: "reading"}`. |
| `GET /api/parents/{id}/prescriptions` | The list, newest first, with each draft or its confirmed reminders |
| `GET /api/parents/{id}/prescriptions/{pid}` | While `reading`, asks Sarvam once and saves the draft when it is done. The dashboard asks every 3 seconds. |
| `PUT /api/parents/{id}/prescriptions/{pid}/confirm` | `medicines[]` (at most 12: name, strength, slots, days) and `follow_up`. Replaces that document's reminders in one transaction. |
| `DELETE /api/parents/{id}/prescriptions/{pid}` | Removes it and its reminders. 204. |

The dashboard drives the waiting, so there is no background task to lose when the server restarts. A raw body needs no new form-parsing
dependency, and the size limit applies while it is being read.

| Problem | Answer |
| --- | --- |
| Not a PDF, JPEG or PNG, judged by its first bytes | 415. Nothing is sent. |
| Over 10 MB, over 5 pages, or a locked or damaged PDF | 413 or 422, saying which. Nothing is sent. Pages are counted with `pypdf` (new dependency, pure Python). |
| Over `MAX_DAILY_DOCUMENT_PAGES_PER_USER` (default 10, about ₹10) | 429. Counted before sending, and given back if Sarvam does not accept the job. |
| No `SARVAM_API_KEY` | 503, "Reading documents is not set up on this server." |
| Timeout while submitting | One retry with the same `Idempotency-Key` (our row's id), then 503 |
| 400, 401, 402, 403, 413 from Sarvam | 503, "not available right now". The status is logged, never the content. |
| 429, 5xx, or no answer | 503, "busy, try again in a minute" |
| `failed`, `rejected`, or nothing readable | Status `failed`, "We could not read this. Try a sharper, straight photo." |
| `partially_completed` | Shown for review, with a warning that some pages could not be read |

### Part 2: The demo for judges

**It runs entirely in the browser, with no backend.** This is the main design choice. On 25 December the live site's API took **50 seconds**
to answer its first request, because its host puts it to sleep, and 0.4 seconds after that. A demo that signs in to a server would show most judges
a blank wait. It would also need a public account, resets, limits, and Sarvam credit that anyone could spend.

- **"Try the live demo"** on the landing and sign-in pages opens `/demo`, which starts the demo and goes to the real dashboard. `/demo` can also be linked directly.
- **Same screens, different answers.** `createApiClient` already accepts its own `fetch`. In the demo it gets one that answers from sample
  data in memory. Every screen a judge sees is the shipped one. The sample data loads only when the demo starts.
- **No request leaves the browser for our API,** and there is a test for that.
- A banner on every page says that the people are invented, with "Exit demo" and "How this was made". A real sign-in in the same browser
  is untouched: the demo lives in `sessionStorage`.

| Invented person | Language | What a judge sees |
| --- | --- | --- |
| Sunita | Hindi | Knee pain in the note, an evening medicine she forgot, a week of trends |
| Meenakshi | Tamil | A good day, and the note read in another language |
| Basanti | Odia | A sample prescription, what Document AI read from it, and the call that asks about it |

- **The content is real output, not written by us.** The transcripts, notes, translations, audio and prescription reading are recorded from
  live Sarvam runs with an invented parent and a synthetic voice, by the script in commit 1. The page says so. We check Sarvam's terms before publishing the voices.
- **Each person has a call to listen to,** both sides, under a minute. Hearing it is the quickest proof of what this is.
- **Works in the demo:** opening calls, listening, changing the reading language, trends, confirming the sample prescription, and "Say it in their
  language" with three ready sentences in all ten languages.
- **Does not work, and says why:** calling, typing your own sentence, uploading your own document, adding people. No fake success messages.
- Dates are relative to today, so it never looks old. Phone numbers are the repeated-digit placeholders the safety scan accepts.

### Part 3: The README

Order: what it does in two sentences, a picture of the dashboard, how to open the demo, the diagram, the five products, the ten languages, the measured numbers, then today's
setup and limits. It must still be true: each claim links to the code or the command that proves it. "Five products" appears only once Document AI works.

```mermaid
flowchart LR
  family([Family]) --> web[Dashboard<br/>Next.js]
  web <--> api[Backend<br/>FastAPI]
  api <--> db[(SQLite or<br/>Cloudflare D1)]
  web -- photo or PDF --> api
  api --> doc[Document AI<br/>reads the prescription]
  doc -- family confirms --> db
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
  note --> tr[Mayura / Sarvam Translate]
  tr -- in your language --> web
```

**Numbers we can already defend,** from the live runs of 25 December (method: whole calls through the real voice pipeline and real Sarvam
APIs; the phone line was replaced and the parent was a synthetic voice, so no telephone delay is included):

| Measure | Result |
| --- | --- |
| Languages that completed a whole call | 10 of 10 |
| From the parent falling silent to the reply starting, 75 replies in 25 calls | median 1.7 s, 90% within 1.9 s |
| Greeting starts after they pick up (beyond our deliberate pause), 25 calls | median 0.2 s |
| Pain reported by the parent that reached the note's summary, 60 notes (PR #44) | 58, up from 27 |
| `verify.py run` and negative controls | 43 of 43, and 16 of 16 |

They are measured again with commit 1's script on the final code, and the README shows those results with their date.

### Problems found while planning

Scored with the review rule at the end of this file.

| Problem | Often × bad | Action |
| --- | --- | --- |
| A judge's first visit waits 50 s for the sleeping API | 9 × 8 | Part 2 needs no backend |
| A misread medicine is spoken to a parent | 4 × 9 | Confirm step, enforced in the query |
| Handwritten prescriptions are read badly | 6 × 5 | Decision rule in commit 3; review screen |
| A 9 AM call never asks about evening medicines | 9 × 4 | Look back 14 hours |
| Every confirmed medicine is listed as a worry in the note | 8 × 3 | Commit 5 |
| A long PDF costs up to ₹500 | 2 × 7 | Page and daily limits, commit 3 |
| **On the live site today:** no scheduled call can be placed while its host is asleep, and its voice agent is not connected | 10 × 7 if real calls are expected there | Maintainer's decision 4 |
| Two medicines with nearly the same name are mixed up in the call's record | 1 × 4 | File an issue |
| Two family members confirm at the same moment; the last one wins | 1 × 2 | File an issue |

### Commits

Each passes the backend tests on SQLite and the D1 stand-in, the frontend checks and the safety scan, and leaves the app working.

1. **`test: check whole calls against the real service`**: `scripts/check_calls_live.py`, a tidy version of the harness that found the defects in PR #44.
   It prints the README's numbers and can save a call's sample data and audio. It never dials, never runs in CI and never uses the real database.
   *Check:* it runs against the local Sarvam stand-in in the test suite; one live run for all ten languages, with its exit code and output reported.
2. **`feat: a demo that needs no account`**: `/demo`, `frontend/src/lib/demo/`, the banner, the buttons, three people with recorded calls.
   *Check:* unit tests that every path the dashboard uses has an answer, that unknown paths fail loudly, that nothing calls the network, and that a real sign-in survives.
   Under 2 MB in all, and none of it on the normal dashboard.
3. **`feat: read prescriptions with Sarvam Document AI`**: `scripts/check_documents_live.py` **first**, then `backend/app/services/document_ai.py`, the two schemas, the times parser, settings.
   *First, live:* six invented pages (printed English, printed Hindi, a table, a handwriting font, a lab report, a blurred photo), about ₹20.
   It records the real shape of `annotations` for lists, of a failed job, and the time taken.
   *Decision rule:* if Extract finds fewer than 9 of 10 medicine names on the printed pages, stop and report. If only handwriting fails, compare Parse with
   `content_type: mixed` followed by Sarvam 105B, keep the better, and state the limit on the upload screen.
   *Check:* exact requests; every row of the problem table; the time codes; no content, name or key in the logs.
4. **`feat: let the family confirm what was read`**: tables, readiness check, router, daily limit.
   *Check:* an M2.4 database gains the tables and keeps its rows; ownership; confirming twice replaces; deleting an account leaves nothing; a lost answer does not pay twice.
5. **`feat: ask about confirmed medicines in the call`**: `prompts.py`, `agent.py`, `summarize.py`.
   *Check:* a draft never reaches a prompt; the right doses at 9 AM, 3 PM and 10 PM, across midnight and outside IST; ended courses are dropped; a medicine name that
   contains instructions stays inside the data block; no strength in the prompt; the existing prompt is unchanged for a parent with no reminders.
6. **`feat: add prescriptions on the dashboard`**: upload, progress, review and confirm; Basanti's sample in the demo.
   *Check:* states (reading, uncertain, failed, limit, not set up); by keyboard and on a phone; the retention notice comes before the file picker.
7. **`docs: five Sarvam products, a diagram and measured results`**: README, landing page, privacy page, `.env.example`.
   *Check:* the diagram renders on GitHub; every number comes from a run named beside it; the setup steps are followed from a fresh clone.
8. **`test: verify prescriptions and the demo`**: the feature page, legs and controls below; `verify.py run` and `negative_controls.py` on the clean commit.

| New leg | Proves |
| --- | --- |
| `api-prescriptions` | Upload to confirm against a Document AI stand-in: limits, outage, lost answer, ownership, on both databases |
| `voice-medicine-reminders` | A real pipeline call whose prompt holds only the confirmed, due medicines |
| `ui-prescription` | Upload, mark uncertain, correct, confirm, delete; a failure; a phone |
| `ui-judge-demo` | From the landing page to a played call, a translated note and a confirmed prescription **with the API stopped** |
| `api-older-database-upgrade` (extended) | An M2.4 database gains the new tables |

Negative controls, each of which must make its leg fail: an unconfirmed draft used in a call; no page limit; no ownership check on a prescription; the demo calling
the network.

**If time runs short,** cut from the end of this list: lab reports, follow-ups, the extra demo sentences. Commits 1, 2 and 7 stand without Document AI, with the
README still at four products. Do not ship 5 without 4. Also worth 10 points each and not code: a demo video and Sarvam's feedback form.

### Public-safety checklist

- [ ] No key, account ID, database ID, agent ID or hosting address in any file, sample, screenshot or commit message
- [ ] Every sample document is generated by our script, with invented names, a clinic that does not exist and a "SAMPLE" mark. No real prescription is ever committed.
- [ ] Phone numbers have five repeated digits; emails are at `example.com`
- [ ] Sample audio holds only synthetic voices and carries no metadata; images and PDFs have theirs removed
- [ ] Logs hold statuses and our own IDs only: no document content, medicine, file name or Sarvam `job_id`
- [ ] The upload screen and the privacy page say what is sent to Sarvam and that it may be kept there for up to 45 days
- [ ] No employer or private project name; `python scripts/public_safety_scan.py` passes with the private list on every commit

### Done when

- With the API stopped, a new visitor goes from the landing page to hearing a call in two clicks.
- A photographed prescription becomes a confirmed reminder, and a live call in at least Hindi, Tamil and Odia asks about it by name.
- No unconfirmed medicine can reach a call, proved by a test and a negative control.
- An M2.4 database upgrades without losing a row, on SQLite and on the D1 stand-in.
- CI passes with no keys, the safety scan is clean, and `verify.py run` and `negative_controls.py` pass on the clean commit.
- The live scripts have been run, or are reported as not run. Then a fifth code review, appended to `docs/REVIEW.md`, using this rule:

> Rate each bug from 1 to 10 on how often it would happen and how bad it would be. If the two scores multiplied are below 5, just file it as an issue and leave the code alone.

### Decisions for the maintainer

Work can start on the defaults.

1. **May the README link to the live site?** Earlier audits kept hosting addresses out of the repository, but judges read the README first. *Default: no. It goes in the
   repository's website field and the submission form,* and the README says "open the live site and press Try the live demo".
2. **The companion's name.** The request for this milestone calls her Nisha; the app, the ten greetings and the recorded calls say **Asha**. *Default: keep Asha.*
3. **Should the demo also have something live,** such as typing a sentence to translate? It needs a public endpoint that spends Sarvam credit and a server that is awake.
   *Default: not in M2.5.*
4. **Is the live site meant to place real calls?** That needs a host that never sleeps, with the voice agent on. *Default: no; it is for the demo, and a video shows a real call.*
5. **Leave the strength out of the call?** *Default: yes.* The family sees it; the companion only asks whether the medicine was taken.

**Not in this milestone:** checking medicines against each other, reminders outside the daily call, several files at once, medicine names in regional scripts, and
interpreting lab results.

## M2.4: Ten Indian languages and Sarvam Translate

**Status: built and merged in PR #34.** Checked against the live service afterwards; PR #44 fixes what that found. Older milestones follow below.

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
| `VOICE_PROVIDER=sarvam`. `gemini_live` only with `ALLOW_UNCHECKED_VOICE=true`, never as a fallback. | Gemini Live makes sound itself, so nothing it says can be checked or kept off medicines. |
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
