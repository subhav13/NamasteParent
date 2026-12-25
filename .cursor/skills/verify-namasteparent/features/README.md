# Feature map

Pick the feature your change touches and drive it. Guardrail legs matter as much as happy paths.

| Feature | Legs | Guardrails covered |
| --- | --- | --- |
| [dashboard-family-status](dashboard-family-status.md) | `ui-dashboard-status`, `ui-dashboard-stale-status` | Old or missed check-ins never show as fine |
| [add-family-and-schedule](add-family-and-schedule.md) | `ui-add-parent`, `ui-change-schedule`, `ui-check-in-now`, `api-manual-call-outside-hours` | Consent required, no calls at night |
| [local-scheduler-and-retries](local-scheduler-and-retries.md) | `api-no-duplicate-scheduled-calls`, `api-webhook-signature`, `api-no-answer-retry-cap`, `api-dropped-call-rung-once-more` | No duplicate calls, bad webhook secret refused, retry cap |
| [sarvam-voice-pipeline](sarvam-voice-pipeline.md) | `voice-round-trip`, `voice-model-timeout-fallback`, `voice-provider-fallback` | Model timeout, missing key |

A change that no leg reaches is **unverified**: say so, or add a leg.
