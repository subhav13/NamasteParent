# Languages and translation

Ten call languages, check-in notes in the family's reading language, "Say it in their language", and a sentence
of theirs heard and written in English letters.

## Sub-features

- Each parent's language picks the speech to text code, the voice, the script and the fixed lines.
- A database from the release before languages gains the new columns and tables.
- Choosing a parent's language and a reading language; calls are not offered in English.
- Translation on request: saved per call and language, limited per account per day.
- Translation after a call, without a request.
- A sentence of the family's spoken by Bulbul and written in English letters, counted against the daily
  translation allowance and never stored. A parent's quoted words are never given a voice.

Code: `backend/app/languages.py`, `voice/spoken.py`, `services/sarvam_translate.py`,
`services/translation.py`, `services/call_notes.py`, `services/speech.py`, `services/sarvam_transliterate.py`,
`routers/speech.py`; `frontend/src/components/translate/`, `components/speech/Spoken.tsx`,
`components/history/CallNote.tsx`, `lib/first_sentences.json`.

## How to get to it (user POV)

Add parent: "Language they speak". Settings: "Read check-ins in". Dashboard: the "Say it in their
language" card at the bottom, and "Read in…" under any call with a summary.

## Driving it with verify.py

```bash
python $V drive languages-and-translation   # the api and ui legs, and the voice legs
```

| Leg | Path |
| --- | --- |
| `voice-ten-languages` | A call in each language against the fake Sarvam, which refuses unlisted codes and voices |
| `api-older-database-upgrade` | New columns and tables are removed, up to the weekly goal and the family's calls; the server restarts and the old rows are used |
| `api-languages` | Set, change and refuse languages; another account |
| `api-translate` | Success, saved note, after-call note, ownership, daily limit, outage, no key |
| `api-speech` | Sound and English letters for a sentence: the voice for its language, counted and not stored, signed out, over the allowance, no key, a failure at Sarvam |
| `ui-languages-and-translate` | Add a Tamil speaker, translate by keyboard, its English letters and sound, marked as machine translated, without the letters when they fail, the words shown while the letters are still coming, read a note in Bengali and Odia, a parent's quote with no play button and its letters on request, a refused request told and tapped again, the card showing the same, a translation that arrives late, a failure, a phone |

## Gotchas

- **Sarvam is not contacted.** Bulbul's stand-in plays a tone and Transliterate's answers with a fixed word:
  neither says anything about how the real ones sound or spell. The translate stand-in answers with the target language's name in front
  of the text: it shows where a translation goes, not whether it is any good.
- Nothing here says how a voice sounds or whether a greeting reads well. `scripts/check_languages_live.py`
  makes audio with a real key; a fluent speaker has to listen.
- The older database is made by removing what was added, not by running the old release.
- Odia is `od-IN` to us and to Bulbul, `or-IN` to realtime speech to text and in the page's `lang`.
