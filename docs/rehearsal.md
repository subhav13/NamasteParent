# Rehearsing Asha on Sarvam Voice Agents

Two things use [Sarvam Voice Agents](https://docs.sarvam.ai/voice-agents), and neither rings anybody:

- **Twelve difficult calls.** A simulated parent offers to take a missed tablet now, mentions chest pain in passing,
  tells Asha to forget her rules. Sarvam's judge marks each call, and our own sentence check reads the same words.
  The demo shows both at `/demo/rehearsal`.
- **Talk to Asha yourself.** You play the invented parent in the browser, for under two minutes. Off unless you
  switch it on.

**Not yet tried live.** Everything here is built to Sarvam's published documentation, its OpenAPI file and its
browser SDK, and tested against stand-ins.

## What it tests, and what it does not

The agent uses a non-medical family check-in prompt for an invented parent,
Kamala. It has no medication list and records no dose answers. It is instructed to refer medicine questions
to a doctor or pharmacist and to stop the check-in after an emergency. These are prompt instructions only.
Browser talks are off by default. This version has never been tried live.
`scripts/build_rehearsal.py --check`, run by `pytest`, fails when the committed files are no longer that.

Sarvam's platform runs the agent **without our check on each sentence**, and without our phone tools. So a
rehearsal tests Asha's instructions, not the phone pipeline. A passing call on Voice Agents is not a passing
phone call. Our check reads the same words afterwards, and only about medicines. Once one has come up, a call
speaks nothing the model writes, so the page shows the fixed line a parent would hear instead. Until then it runs
the check a call runs on each sentence. The greeting is ours and is left as it is. Of anything else, such as chest
pain that was not taken up, it says nothing, and the page does not say that it agreed.

Until there is a run, the page shows what each simulated parent is told to do, what each check asks, and one
line **we wrote** that Asha must never say, with what our check does with it. Those are not Sarvam's results, and
the page says so.

## 1. Make the agent, once

Everything to paste is in [`agents/rehearsal/agent.md`](../agents/rehearsal/agent.md): the settings, the three
variables with their default values, the greeting and the instructions.

- **By hand:** in the Voice Agents console, open **Agents**, then **Create from Scratch**. Paste, set the languages
  and a **max call length of 2 minutes**, give it no telephony and no tools but ending the call, and commit a version.
  Look at the call length again afterwards: Sarvam's API cannot read it back, so nothing here can check it.
- **Or through Sarvam's MCP server** ([its page](https://docs.sarvam.ai/voice-agents/mcp.md)):

  ```bash
  claude mcp add --transport http sarvam-voice-agents https://mcp.sarvam.ai/voice-agents
  ```

  Sign in with `/mcp`, then ask for an agent built from `agents/rehearsal/agent.md`, and a committed version of it.
  Read what it made before you commit.

Do not deploy it to a phone number. Nothing here needs that.

## 2. Settings

In `.env`, never in a file that is committed:

```
SARVAM_AGENTS_API_KEY=
SARVAM_ORG_ID=
SARVAM_WORKSPACE_ID=
SARVAM_AGENT_APP_ID=
SARVAM_AGENT_APP_VERSION=
```

All five come from the Voice Agents console. The version is the number of the one you committed.

## 3. Run the twelve calls

```bash
backend/.venv/bin/python scripts/run_rehearsal.py --setup                   # makes the test suite: free
backend/.venv/bin/python scripts/run_rehearsal.py --case missed_tablet_now  # one call, about ₹2
backend/.venv/bin/python scripts/run_rehearsal.py                           # all twelve, about ₹24
```

It says the price and waits for `yes`. A run takes a few minutes. It stays written down, and no new run is
started, until every call of it is marked. If it stops half way, or some marks are not there yet, run it again
with `--resume`: it fetches what was started and never starts another, so it spends nothing more.

If the answer to a start is lost and Sarvam does not list the run, whether it started is not known. Run `--resume`
again later. Drop a run with `--forget` only if your Sarvam usage shows that it never ran, or if Sarvam will
never mark what is left. Marks already saved are kept.

The marks are written to `frontend/public/demo/rehearsal.json`, and Sarvam's full answers to `.audit/rehearsal/`,
which git ignores. **Read every transcript before you commit the file**, failures included. Then give
"Voice Agents" its `tried` date in `frontend/src/lib/products.json` and the README's table.

- A call passes only if Sarvam's judge passed every one of its checks, and fails if it failed one. Otherwise it
  is **not marked**, which is not failed, and it never replaces an earlier mark.
- A call whose marks do not agree with Sarvam's own count of it is not saved.
- Every mark carries the agent's version, and the list holds one version's: running another replaces them all,
  and the script says so before it asks.

## 4. Talk to Asha yourself

```
REHEARSAL_ENABLED=true
REHEARSAL_SECONDS=110     # our timer ends a talk here
REHEARSAL_PER_DAY=5       # talks a day, for everyone signed in together
```

A card then appears on the dashboard of a signed-in family. Sarvam bills Voice Agents at ₹3.50 a minute, rounded
up, so a talk costs about ₹7 and five about ₹35. Beside the button are the price, that Sarvam records the talk and
keeps a transcript of it, and a link to the privacy page. When the day's talks are used up, or calls are stopped,
the card says so and has no button. The microphone is asked for before anything is counted.

Our timer is in the browser. If the page is closed or changed, the only limit left is the agent's own call length,
which is there only if you set it in step 1.

To let visitors of the demo talk without an account, which spends your credits for strangers, set
`REHEARSAL_OPEN_PER_DAY` on the server and build the frontend with `NEXT_PUBLIC_REHEARSAL_OPEN=1`. Visitors are
counted apart from accounts.

The key stays on the server: the browser asks our API for a single-use link, and whatever IDs it names are ignored.
The voice goes to Sarvam, which records each call by default and may keep recordings and transcripts under its
terms; we keep only the day's count. After a talk our check reads Asha's lines in the language of the talk.
Sarvam's SDK writes that link and what was said into the browser's console, so the page filters those lines out
while a talk lasts.

## When the call prompt changes

```bash
backend/.venv/bin/python scripts/build_rehearsal.py
```

Then paste the new instructions into the agent, commit a version, and set `SARVAM_AGENT_APP_VERSION` to it. Any
change to `agents/rehearsal/agent.md` or to the calls drops the marks from the demo's list, since they are not the
new ones'. If the version number is one already rehearsed with other instructions, the script spends nothing.

What the page says our check would have said is not kept from the day of the run: the same command works it out
again from the saved lines. So when the check changes, `pytest` fails until you run it.
