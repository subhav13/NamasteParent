# Accounts and sign-in

Who may use this server, and what each account can reach. Every account can place calls that are
billed to whoever runs the server.

## Sub-features

- Register and sign in with email and password; a signed token good for seven days.
- Sign-up is open in development and closed when `APP_ENV=production`, unless
  `ALLOW_REGISTRATION` says otherwise.
- Ten wrong passwords lock an email for fifteen minutes.
- One account can never read or change another's family.
- Sign out in the dashboard; reload stays signed in.
- The exported pages are seen before their scripts arrive. Nothing on `/`, `/demo` or `/login` can be pressed or
  typed in until the page can act on it (`lib/useHydrated.ts`): a form pressed early sent itself to `/login?` and
  emptied what was typed. `src/lib/early.test.ts` draws every page and fails on a control that is ready too soon.

Code: `backend/app/routers/auth.py`, `app/security/`, `app/services/auth_service.py`,
`app/dependencies.py`, `frontend/src/lib/session.ts`, `frontend/src/app/login/page.tsx`.

## How to get to it (user POV)

`/login`: "Sign in", or "Create a new account". "Sign out" is at the top of `/dashboard`.

## Driving it with verify.py

```bash
python $V drive accounts-and-sign-in
```

| Leg | What it does | Passes when |
| --- | --- | --- |
| `api-sign-in` | registers, guesses, forges tokens, switches to production | 409, identical 401s, bad tokens 401, hash stored and password absent from the database files, 429 after ten, 403 when closed |
| `api-user-isolation` | a second account tries to read, change, pause, remove and ring the first's parent | every attempt 403, nothing changed |
| `ui-register-and-sign-in` | creates an account in the browser, reloads, signs out, signs in | stays signed in over a reload, signed out after sign-out, wrong password explained |
| `ui-before-the-page-is-ready` | holds every script back on `/login`, `/` and `/demo`, then lets them arrive | nothing can be pressed or filled in while they are held; then what is typed signs in and one tap plays the moment |

## Gotchas

- The harness signs tokens with its own `JWT_SECRET`, which is how the leg can forge an expired
  one. It accepts nothing outside a run.
- The lockout is kept in memory, per email: a restart clears it.
- The static server copies `_headers`, so the framing check proves the file, not Cloudflare.
