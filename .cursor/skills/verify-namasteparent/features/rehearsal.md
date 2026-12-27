# The rehearsal

Twelve difficult calls on Sarvam Voice Agents, and "Talk to Asha yourself" in the browser. No phone call is placed.

## Sub-features

- `services/rehearsal.py` writes the agent from the prompt real calls use, and the twelve cases.
  `scripts/build_rehearsal.py --check` fails when the committed files are not that.
- `services/voice_agents.py` can make only the requests in its `ROUTES`: none places a call.
- `scripts/run_rehearsal.py` says the price and asks; `--resume` never starts a run.
- `routers/rehearsal.py` answers the SDK's request for a link with the server's key and IDs. Off unless switched on.
  A day's talks are counted before one starts.
- The panel downloads the SDK on the tap, asks for the microphone first, ends itself, and keeps the SDK's lines out
  of the console. Our sentence check then reads what was said.
- `/demo/rehearsal` shows the calls, and after a run their marks, failures included.

## Driving it with verify.py

```bash
python $V drive rehearsal
```

| Leg | Path |
| --- | --- |
| `api-voice-agents` | The committed files are the app's prompt; off, nothing is offered; the browser gets no key or ID; the day's count and the stop switch; the script's setup, price, run, `--resume`; every body as the published file says; no dialling address |
| `ui-hard-calls` | The demo's page, before and after a made-up run, asking no server; then Sarvam's own SDK in Chrome with a fake microphone: nothing before the tap, a refused microphone, a talk, the unsafe line struck out by our check, the timer, leaving the page, Asha hanging up, a day used up, microphone and socket closed each time |

## Gotchas

- Voice Agents is a stand-in: its test runs follow the published OpenAPI file, and its socket speaks what
  `@sarvam/voice-agents-sdk` 0.0.42 sends and reads. None of it has been tried with a key.
- The stand-in always has Asha say "take it now". That is what our check is there to catch, not what she is expected
  to say.
- The demo's real marks in `frontend/public/demo/rehearsal.json` change with a run, so legs and tests use their own.
