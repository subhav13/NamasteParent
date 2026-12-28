# Sarvam voice pipeline

The check-in conversation: Saaras v4 speech to text, Sarvam 105B, Bulbul v4 Flash speech.

## Sub-features

- A turn of speech becomes a transcript, a reply and reply audio.
- A slow model: ask the parent to repeat, then say goodbye, hang up and record our failure.
- Provider choice: Sarvam. Gemini Live only when chosen and `ALLOW_UNCHECKED_VOICE` is set, never as a fallback.
- **The medicine boundary** (`voice-medicine-boundary`, `bounded.py`): once a medicine comes up, or in a turn with
  an unlisted word, only our lines are spoken; our code asks each dose; only a closed yes to it says "taken".
- The sentence rules behind it (`voice-spoken-guard`, run with the boundary held open inside the harness): a dose
  instruction stops the reply, a remark about taking notes is not said, and the voice, the transcript and the
  model's memory get the same words. A call for help picks our own emergency line.
- A second opinion (`second_opinion.py`, off unless `SPOKEN_SECOND_OPINION`) may stop one more sentence. It is
  never asked about emergency advice, and after 0.4 seconds the sentence rules decide alone. The late request is
  left to finish, so that its connection stays open; the connection is opened as the call starts.

Code: `backend/app/voice/sarvam_bot.py`, `sarvam_services.py`, `bounded.py`, `everyday.py`, `spoken_guard.py`,
`guard_phrases.py`, `agent.py`, `session.py`.

## How to get to it (user POV)

The parent answers the phone and talks. There is no screen; the result appears later as a
transcript and summary on the dashboard.

## Driving it with verify.py

```bash
python $V drive sarvam-voice-pipeline     # all the voice legs run together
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
- The Gemini Live conversation itself is not driven; only the choice of provider is, and neither the boundary nor
  the sentence rules cover it.
- The leg proves the check sits in the pipeline, not how much it catches. That is measured by
  `tests/voice/test_spoken_guard.py` on recorded replies.
