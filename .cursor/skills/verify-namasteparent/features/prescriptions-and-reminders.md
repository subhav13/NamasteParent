# Prescriptions and medicine reminders

A photo or PDF becomes fields, the family corrects and confirms them, and the next calls ask about those medicines.

## Sub-features

- What may be uploaded, and what it costs: type by first bytes, 10 MB, 5 pages, 10 pages a day per account.
- Reading by Sarvam Document AI, as a job the dashboard asks about until it is done.
- Times of day worked out by our own code from what is printed.
- Confirming, changing and removing. Only confirmed medicines become reminders.
- The companion is told of confirmed doses that came due in the last 24 hours and since the last call that found
  them taken, and of a visit within three days.
- A confirmed medicine counts like the "takes medicines" box: in the prompt, the scores and the chart.
- A forgotten dose is saved as missed, so the chart, the score, the coverage and the headline agree.
  "Will take it later" stays pending.
- A lab report can be kept with nothing to remind about.
- A call asks only about meals that are due, and its note cannot report one the clock has not reached.

Code: `backend/app/services/prescriptions.py`, `document_ai.py`, `dose_times.py`, `reminders.py`,
`routers/prescriptions.py`, `services/call_plan.py`, `voice/prompts.py`; `frontend/src/components/prescriptions/`, `lib/prescriptions.ts`.

## How to get to it (user POV)

Dashboard, a family member, "Medicines".

## Driving it with verify.py

```bash
python $V drive prescriptions-and-reminders   # the api and ui legs, and the voice legs
```

| Leg | Path |
| --- | --- |
| `api-prescriptions` | Refusals, upload with a lost database answer, reading, confirming, ownership, outage, daily limit, removal |
| `voice-medicine-reminders` | From database rows to what the model is told: only confirmed, due medicines, and no strength |
| `voice-call-plan` | By the parent's clock: a meal not yet due, a dose due after the last "taken", and what the saved note may say |
| `ui-prescription` | Notice, wrong file, reading, unsure name, correction and confirming by keyboard, the chart it brings, change, failures, a phone, a lab report kept |
| `api-older-database-upgrade` | (languages) also adds these tables to an older database |

## Gotchas

- **Sarvam is not contacted.** The stand-in reads the same page whatever it is sent (`scripts/read_document.json`). How well
  real pages are read is measured by `scripts/check_documents_live.py`.
- The stand-in answers "running" the first time a job is asked about, so the dashboard needs a second look, 3 seconds later.
- What the companion then says is up to the model: `scripts/check_calls_live.py` checks that it names the medicine.
