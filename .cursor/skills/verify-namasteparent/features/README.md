# Feature map

Pick the feature your change touches and drive it. Guardrail legs matter as much as happy paths.

| Feature | Legs | Guardrails covered |
| --- | --- | --- |
| [dashboard-family-status](dashboard-family-status.md) | `ui-dashboard-status`, `ui-dashboard-stale-status`, `ui-care-brief`, `ui-care-truth`, `api-family-calls`, `api-note-evidence` | Only the parent's own line is quoted and never an unsure one, old or missed check-ins never show as fine, a bad night is never green, urgent words stay until a talk, one day is not a pattern, one count a day, another family's calls, no number or strength in the family note |
| [add-family-and-schedule](add-family-and-schedule.md) | `ui-add-parent`, `ui-change-schedule`, `ui-check-in-now`, `api-manual-call-outside-hours` | Consent required, no calls at night |
| [local-scheduler-and-retries](local-scheduler-and-retries.md) | `api-no-duplicate-scheduled-calls`, `api-webhook-signature`, `api-no-answer-retry-cap`, `api-dropped-call-rung-once-more` | No duplicate calls, bad webhook secret refused, retry cap |
| [accounts-and-sign-in](accounts-and-sign-in.md) | `api-sign-in`, `api-user-isolation`, `ui-register-and-sign-in`, `ui-before-the-page-is-ready` | Sign-up closed in production, bad tokens refused, no reaching another account |
| [database-backends](database-backends.md) | `api-database-rules`, `api-one-winner`, `api-restart-keeps-retry`, `api-database-outage`, `api-outage-at-call-end`, `api-lost-answer` | Family limit, one winner, retries survive a restart, outage blocks calls, no result or retry lost |
| [sarvam-voice-pipeline](sarvam-voice-pipeline.md) | `voice-round-trip`, `voice-model-timeout-fallback`, `voice-provider-fallback`, `voice-medicine-boundary`, `voice-spoken-guard` | Model timeout, missing key, nothing of the model's once a medicine comes up, no unproven "taken", no dose instruction or silence, a second check that never holds up a reply |
| [languages-and-translation](languages-and-translation.md) | `voice-ten-languages`, `api-older-database-upgrade`, `api-languages`, `api-translate`, `ui-languages-and-translate` | Odia's two codes, older databases, another family's call, daily limit, no key |
| [prescriptions-and-reminders](prescriptions-and-reminders.md) | `api-prescriptions`, `api-second-reader`, `voice-medicine-reminders`, `voice-call-plan`, `ui-prescription`, `ui-two-readers` | Nothing unconfirmed reaches a call, a difference between two readers is left to the family, a confirmed medicine counts, only what is due, daily pages, another family's prescription, the page is not stored |
| [ask-her](ask-her.md) | `api-questions`, `voice-family-question`, `ui-ask-her` | No medicine, dose or treatment in a question, one request a note, nothing heard kept until confirmed, an unanswered one comes back, another family's questions |
| [rehearsal](rehearsal.md) | `api-voice-agents`, `ui-hard-calls` | The agent is the app's own prompt, no request can place a call, the browser gets no key, off unless switched on, a day's talks counted, a talk ends itself and closes the microphone, a failed call is shown |
| [judge-demo](judge-demo.md) | `ui-judge-demo`, `ui-no-server`, `api-dubbing`, `ui-dubbed-moment` | No dub asks for a clone or takes another recording, the original is always heard first and a dub says whose voice it is not, a paid run can be finished without paying again, the dubs are on screen when the sound ends, asks no server for anything, rings nobody, no medicine named before it is confirmed, none blamed that was left out, the story fits two minutes, no sign-in without a server |
| [test-harness](test-harness.md) | `harness-quiet` | No browser makes a sound, and only one file starts one |

Every `api-*` leg runs on SQLite and again on the D1 stand-in (`<leg>@d1`).

A change that no leg reaches is **unverified**: say so, or add a leg.
