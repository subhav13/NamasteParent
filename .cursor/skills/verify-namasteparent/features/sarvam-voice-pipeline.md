# Sarvam voice pipeline

The check-in conversation: Saaras v4 speech to text, Sarvam 105B, Bulbul v4 Flash speech.

## Sub-features

- A turn of speech becomes a transcript, a reply and reply audio.
- A slow model: ask the parent to repeat, then say goodbye, hang up and record our failure.
- Provider choice: Sarvam when it has a key, Gemini Live otherwise, refuse to start with neither.

Code: `backend/app/voice/sarvam_bot.py`, `sarvam_services.py`, `agent.py`, `session.py`.

## How to get to it (user POV)

The parent answers the phone and talks. There is no screen; the result appears later as a
transcript and summary on the dashboard.

## Driving it with verify.py

```bash
python $V drive sarvam-voice-pipeline     # all three voice legs run together
```

`legs_voice.py` runs the real pipeline against the fake Sarvam servers and call harness from
`backend/tests/voice/`. Assertions cover the model names, manual endpointing, the
`api-subscription-key` header, reply audio bytes and both sides of the transcript. Proof:
`results.json` (`sarvam` block) and `transcripts/voice-*.txt`.

## Gotchas

- **Sarvam is not contacted.** A pass proves our client speaks the protocol the fakes imitate,
  not that Sarvam accepts it or how the Hindi sounds. That needs a live call with a real key.
- Silero voice detection is replaced by a loudness stand-in, so turn timing on real phone audio
  is unproven.
- The model timeout is shortened from 6 seconds to 1.
- Reply wait times measure local plumbing only. Never quote them as product latency.
- The Gemini Live conversation itself is not driven; only the choice of provider is.
