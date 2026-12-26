# Ask her for me

A family member says or types a question. It is checked, confirmed, asked on the next call, and answered with a line
of the parent's own, or given back to the family.

## Sub-features

- `services/dictation.py` sends a voice note to Sarvam's Dictate once. Odia goes as `or-IN`. The recording is not kept.
- `services/questions.py` refuses any medicine, dose or treatment, in ten languages and English, in what was heard and
  in what was confirmed, when saved. The confirmed text is checked again when a call starts.
- A call is given at most two questions, the oldest first, as data. The voice agent notes which call has each.
- `services/evidence.py` asks the Decisions model which line answers each. After two calls without an answer the
  question returns to the card.
- The demo shows a sample we wrote, labelled, and takes no question of the visitor's.

## Driving it with verify.py

```bash
python $V drive ask-her
```

| Leg | Path |
| --- | --- |
| `api-questions` | A note heard and checked, one request each, Odia's code; a tablet, a dose, a confirmed name and a medicine in another script refused; what was heard checked too; four at most; the answer as her line, two misses give it back |
| `voice-family-question` | Through the voice agent's own session and the pipeline: the two oldest that pass are told to the model as data, noted on the call, and the answer comes back as her line |
| `ui-ask-her` | Recorded with the browser's own recorder, stopped at 25 seconds, saved; a tablet refused; answered, had and returned ones shown; the demo's sample |

## Gotchas

- Dictate and Decisions are stand-ins built to Sarvam's documentation. Neither has been tried with a key:
  `scripts/check_dictate_live.py` is the maintainer's, and costs credits.
- The microphone is Chrome's stand-in, which hears a tone. The page's clock is moved on to reach 25 seconds.
