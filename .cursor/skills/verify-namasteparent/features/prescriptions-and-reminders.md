# Prescriptions and medicine reminders

A photo or PDF becomes fields, the family corrects and confirms them, and the next calls ask about those medicines.

## Sub-features

- What may be uploaded, and what it costs: type by first bytes, 10 MB, 5 pages, 10 pages a day per account.
- Reading by Sarvam Document AI, as a job the dashboard asks about until it is done.
- Times of day worked out by our own code from what is printed.
- A photo of a prescription is read a second time, by a model on Sarvam's chat API that is told nothing of
  the first reading, once Document AI has taken the page. The page is saved and the upload answered first;
  the form waits for the second reading for its 20 seconds, and after that opens with one. A photo that
  says it is on its side is turned upright for it. Our own rules compare the two
  (`services/comparison.py`): they agree only where the words are the same, or where every word and number
  of both is understood and comes to the same. A difference has to be answered and a line only the first reader saw has to be
  ticked, or the server refuses the confirmation. What only the second saw is a sentence, never a row. A PDF,
  a late, refused or cut-off answer leaves one reading, and the screen says which of these it was.
- Confirming, changing and removing. Only confirmed medicines become reminders.
- A dose is a medicine, a meal and a day (`services/doses.py`). The companion is told of the confirmed doses
  that came due in the last 24 hours and are not yet answered, of those already answered, and of a visit
  within three days. A dose the day before's call asked about and left open is asked about once more, and
  never on a third day. "Will take it later" is not an answer. Said of an earlier day's dose it is about the
  next one, and a dose not yet due does not change the day's status.
- "Taken" needs an answer for every dose that was due. One nobody answered for is "not known": a gap in the
  week and no score.
- A name the model spelled a little differently, or without its form or strength, is the confirmed one, when
  exactly one is that close. "BP tablet" or "the tablet" is a medicine only when just one is left to hear of.
- Each answer counts on the day of its dose: a later call closes or changes that day's chart row and week cell.
- A confirmed medicine counts like the "takes medicines" box: in the prompt, the scores and the chart.
- A forgotten dose is saved as missed, so the chart, the score, the coverage and the headline agree. A call
  about tonight's dose does not take back that last night's was forgotten.
- A lab report can be kept with nothing to remind about.
- A call asks only about meals that are due, and its note cannot report one the clock has not reached.

Code: `backend/app/services/prescriptions.py`, `document_ai.py`, `dose_times.py`, `doses.py`, `reminders.py`,
`routers/prescriptions.py`, `services/call_plan.py`, `voice/prompts.py`, `second_reader.py`, `comparison.py`;
`frontend/src/components/prescriptions/`, `lib/prescriptions.ts`. The demo's example is
`components/demo/TwoReadersExample.tsx` with `lib/demo/second_reading.json`.

## How to get to it (user POV)

Dashboard, a family member, "Medicines".

## Driving it with verify.py

```bash
python $V drive prescriptions-and-reminders   # the api and ui legs, and the voice legs
```

| Leg | Path |
| --- | --- |
| `api-prescriptions` | Refusals, upload with a lost database answer, reading, confirming, ownership, outage, daily limit, removal |
| `api-second-reader` | What the second reader is sent, what each line is marked, what must be answered before confirming, ten invented lines, B6 and B12, a PDF, a refusal, a cut-off and a late answer, switched off, doses and strengths that differ or cannot be read, a sideways photo, an upload answered while the second reader is at work, a restart in between |
| `ui-two-readers` | The two readings side by side with nothing chosen, each way of answering by mouse and keyboard, a phone, a PDF, and the demo's example |
| `api-dose-answers` | From the end of one call to the next one's instructions: one of two answered, "later", a known and a due dose, last night's and tonight's, two names as close as each other, a dose carried to the next day and left alone on the third, "BP tablet", an answer closing an earlier day |
| `voice-medicine-reminders` | From database rows to what the model is told: only confirmed, due medicines, and no strength |
| `voice-call-plan` | By the parent's clock: a meal not yet due, a dose due after the last "taken", and what the saved note may say |
| `ui-prescription` | Notice, wrong file, reading, unsure name, correction and confirming by keyboard, the chart it brings, change, failures, a phone, a lab report kept |
| `api-older-database-upgrade` | (languages) also adds these tables to an older database |

## Gotchas

- **Sarvam is not contacted.** The stand-in reads the same page whatever it is sent (`scripts/read_document.json`). How well
  real pages are read is measured by `scripts/check_documents_live.py`.
- The second reader's stand-in refuses a request that is off the published spec
  (`backend/tests/fixtures/second_reader.json`), and unless a leg says otherwise reads the same medicines as
  Document AI. It waits 3 seconds here for a late answer, not the app's 20,
  and the form 8 rather than 25. Whether the real models read
  these pages is for `scripts/check_second_reader_live.py`, which has not been run.
- The stand-in answers "running" the first time a job is asked about, so the dashboard needs a second look, 3 seconds later.
- What the companion then says is up to the model: `scripts/check_calls_live.py` checks that it names the medicine.
