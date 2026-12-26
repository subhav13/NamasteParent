---
name: verify-namasteparent
description: Launch an isolated NamasteParent (FastAPI backend, Next.js dashboard, Sarvam voice pipeline), drive its real user paths and guardrails, and keep a proof bundle under .audit/proof/. Use to verify a change, prove a fix before claiming it works, or hand a reviewer exact evidence. Never contacts Sarvam, Piopiy or Cloudflare, and never places a call.
---

# Verify NamasteParent

Prove behaviour by running the app, not by reading it. Every run leaves a small bundle that a
reviewer with a fresh context can judge without crawling the repository.

All commands run from the repository root. `V` below is:

```bash
V=.cursor/skills/verify-namasteparent/scripts/verify.py
```

## One-time setup

```bash
python3.12 -m venv backend/.venv && source backend/.venv/bin/activate
pip install -r backend/requirements-dev.txt playwright
playwright install chromium     # skip if Google Chrome is installed: the harness falls back to it
playwright install webkit       # for the leg that checks WebKit is silent too
(cd frontend && npm ci)
```

No `.env`, key or account is needed.

## The whole run

```bash
python $V run      # launch, doctor, drive all, restore, cleanup, report
```

Exit code 0 means every step passed. Use the single steps below while working on a change.
After adding or changing a guardrail, also see it fail:

```bash
python .cursor/skills/verify-namasteparent/scripts/negative_controls.py
```

## Launch

```bash
python $V launch             # both backends and the dashboard
python $V launch --no-web    # backends only, for api-* and voice-* legs
```

- Backend on `127.0.0.1:8001` over a SQLite file, a second on `127.0.0.1:8002` over the D1 client
  and a local stand-in for Cloudflare, dashboard on `127.0.0.1:3000`. If a port is taken, the next
  free one is used and the holder is left alone. Override with `VERIFY_API_PORT`, `VERIFY_D1_PORT`
  and `VERIFY_WEB_PORT`. The ports actually used are printed and stored in `run.json`.
- The dashboard is built as the static export (`next build`) and served the way Cloudflare Pages
  routes it. An existing `frontend/out` is moved aside and put back.
- Ready means `GET /health` (both backends) and `GET /login` (dashboard) answer 200.
- Data is isolated: databases in a temporary folder removed at cleanup, the harness's own
  account and secrets, a fake dialler, and no network beyond loopback. `.env` is never read by
  the launched processes.
- One instance at a time. A second `launch` is refused until `cleanup` has run.

## Doctor

```bash
python $V doctor
```

Read-only. Checks that the processes are the ones this run started, that each backend reports
`ok`, `VOICE_PROVIDER=sarvam`, the local scheduler and the run's own database, that the dashboard
serves `/login`, and that the checkout is still the launched commit. If you have a local `.env`,
it lists which keys are populated or blank by **name only**, and fails if it sets another voice
provider.

## Drive

```bash
python $V drive                                  # everything
python $V drive local-scheduler-and-retries      # one feature
python $V drive api-webhook-signature            # one leg
```

Re-driving is safe: each leg restores the data first. An unknown name is an error. Every `api-*`
leg runs twice, on SQLite and then on D1, where it is recorded as `<leg>@d1`.
The feature map in [features/](features/README.md) lists each leg, the user path it stands for,
its stable selectors and its traps. HTTP legs call the real routes; `ui-*` legs drive the real
dashboard in a browser by ARIA role and label; `voice-*` legs run the real Sarvam pipeline
against local servers that imitate Sarvam.

Control routes under `/__verify__/` exist only in the harness. Use them to set up data and read
state, never as the behaviour being proved.

## Evidence

Everything goes to `.audit/proof/<run-id>/` (`.audit/` is gitignored; `.audit/proof/LATEST`
names the newest run).

| File | What it holds |
| --- | --- |
| `REPORT.md` | Exact code SHA, pass/fail table, what was live vs mocked, disclosed limits |
| `show-me-your-work.tsv` | Append-only, timestamped ledger: command, exit code, status |
| `results.json` | Per leg: assertions, HTTP status and latency, rows before and after, Sarvam and webhook checks |
| `evidence-post-restore.json` | Synthetic rows and timers wiped, processes stopped, ports free, local files unchanged |
| `legs/`, `screenshots/`, `transcripts/`, `logs/`, `doctor.json`, `run.json` | Supporting detail |

Those first four are the bundle to hand a reviewer. Rules:

- Never edit or delete a failed result. A re-driven leg keeps every `legs/<leg>.attempt<N>.json`
  and adds a `superseded` row to the ledger.
- A run on a modified checkout says `UNCOMMITTED changes` in the report. Final proof comes from
  a clean tree.
- Look at the screenshots. A passing selector is not the same as a page that reads correctly.
- Do not commit or upload `.audit/`.

## Cleanup

```bash
python $V restore    # wipe synthetic data while the backend is still up
python $V cleanup    # stop this run's processes
python $V report
```

`cleanup` signals only the process groups this run started, after checking each process ID still
has the start time recorded in `run.json`. It never kills by name or port and never deletes
`.audit/proof/`. Afterwards it records whether the ports are free, the local env files are
unchanged and the working tree matches what it was at launch.

## A real D1 database (optional)

```bash
export VERIFY_D1_ACCOUNT_ID=... VERIFY_D1_DATABASE_ID=... VERIFY_D1_API_TOKEN=...
python $V run --live-d1
```

The `@d1` legs then use Cloudflare itself. The run **deletes every account in that database**, so
it refuses, before writing anything, a database whose name does not end in `-verify` or that
already holds rows. Only `api.cloudflare.com` is reachable beyond this machine. Without this
option nothing here proves how Cloudflare D1 itself behaves.

## Helpers

All in [scripts/](scripts/):

| Script | Role |
| --- | --- |
| `verify.py` | The only one you run |
| `isolation.py` | Dummy settings, no `.env`, loopback-only network. Imported before any app code |
| `harness_backend.py` | The real app and database with stand-ins at its outside edges, plus `/__verify__/` controls |
| `pages_server.py` | Serves the exported dashboard the way Cloudflare Pages routes it |
| `negative_controls.py` | Breaks one rule at a time in a throwaway copy; its leg must fail |
| `scratch_database.py` | The guard that lets `--live-d1` take only a scratch database |
| `legs_web.py` | HTTP and Playwright legs |
| `legs_voice.py` | Voice pipeline legs, using the fakes in `backend/tests/voice/` |
| `browsers.py` | The one place a browser is started, silent, and the guardrail on any other |
| `proof.py` | Ledger, per-leg results and attempt history |

To add a leg, write a function with the `leg(...)` context manager, list it in `API_LEGS` or
`UI_LEGS`, name it in `drive()` in `verify.py`, and add it to its feature file. State honestly
what was live and what was mocked, and see it fail once against broken code before trusting it.
