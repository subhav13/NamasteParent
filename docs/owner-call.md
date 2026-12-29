# One owner telephone test

This is a temporary, isolated API mode. During the window the regular signed-in dashboard API is unavailable. The static recorded demo continues independently. Default deployments have no owner page. The test offers a short Hindi audio check with an AI assistant. It cannot monitor health or handle medical emergencies.

## Before any production change

1. Require independent acceptance of the exact candidate SHA and offline receipts. Confirm the existing Render API service, repository, active SHA, rollback deploy, auto-deploy off, one process, no competing releases, no other active signaling client or external dialer and an approved maintenance window. Verify the rollback version has the shared voice agent disabled. Record only nonsecret identifiers and verification results.
2. Verify the designated owner and the exact owner email out of band. Check only whether that email exists in the designated D1 users table, including deleted rows. If it exists, skip enrollment and privately verify the immutable active owner ID and credentials. Stop on ambiguity. Require explicit owner consent and a verified Indian mobile destination in canonical international format. Verify the separate originating caller ID and dedicated signaling identity. Public registration stays closed. Use private enrollment below only for a verified absent owner.
3. Require proof of existing funded Piopiy and Sarvam entitlements and a hard spend ceiling within the approved existing credits, including rounding, speech and model use. Require no automatic purchases, automatic retries, recording, forwarding, failover or unrelated webhook delivery. Verify the exact provider contract for a single AI call with 15-second ring and 45-second duration limits that survive process death. Verify a top-level UUID `call_id` receipt, matching agent, originating and destination numbers, echoed `owner_attempt` metadata on signaling and authorized hangup. Unknowns block release. An application claim limits submissions, while provider delivery guarantees require provider evidence.
4. Use the existing durable D1 database only after schema review. Apply only the two additive `owner_enrollment` and `owner_call` definitions in [the schema](../backend/migrations/001_schema.sql) through the approved migration workflow. Verify the singleton constraints, PREPARED state and release_sha column. Stop if an earlier owner schema already exists. CREATE IF NOT EXISTS cannot upgrade its CHECK constraint. No service startup migration or family data access is required. Never drop, reset, restore or clone this grant to repeat a test.

**Hangup contract gate.** The installed Piopiy REST SDK uses `POST /v3/voice/call/hangup` with a REST bearer credential, call UUID and `NORMAL_CLEARING`. Require provider confirmation of this route, authorization for the selected agent, ringing and answered termination, acknowledgment schema and independent termination evidence. Resolve any discrepancy with the alternative calls/actions route before approval. An offline wire test cannot establish any of these live capabilities.

## Controlled window after approval

Use protected **service-scoped runtime settings** on the existing API. The image loads dotenv relative to the parent of the application directory. A Render secret file at `/etc/secrets/.env` does not satisfy that lookup. Never import a workstation environment, edit shared groups, print values or pass keys and numbers on the command line.

Keep production auth, D1, webhook security and the communications stop intact. Verify Sarvam selection, the reviewed provider credentials and agent pin, closed registration, shared voice disabled, debugging disabled and optional second opinion disabled. Set the reviewed owner identity and destination privately via `OWNER_ACCOUNT_ID` and `OWNER_DESTINATION`. Allow `OWNER_LIMITS_VERIFIED` only after the above external checks. Activate `OWNER_CALL_ONLY` in the same service-scoped revision. Render supplies `RENDER_GIT_COMMIT`. Never override it.

### Private enrollment on the first sign-in

1. On the trusted owner's computer, in the reviewed `backend` directory run `python -m app.owner_setup` with Python 3.12 and Tk. Use a private desktop with screen sharing, clipboard history and sync off. Choose a unique 16–128 character password twice. Keep it in the owner's password manager. The local window generates a new account UUID, a salted scrypt verifier and a Unix deadline 25 minutes ahead. It closes after five minutes. It sends nothing, saves nothing and never prints settings.
2. Privately paste those three fields and the exact normalized `OWNER_ENROLLMENT_EMAIL` individually in the API service's [protected Environment settings](https://render.com/docs/configure-environment-variables). Keep the full verifier intact, including dollar signs. Clear the clipboard and close the helper. Enter only a verified, independently consented `OWNER_DESTINATION` in canonical +91 format, distinct from the caller ID. Never put the password in Render. If an active account already exists use its approved ID and omit all three enrollment variables (email, verifier and deadline). Never regenerate an identity after an uncertain outcome.
3. Use **Save only**, then deploy only the accepted commit. Verify the live SHA, single process, disabled scheduler, disconnected signaling, unavailable ordinary routes and isolated owner page. Check the prior saved settings can be restored. Startup refuses expired, partial or over-30-minute enrollment settings. An expired window requires disarm and cleanup.
4. The owner signs in at `/owner-call` on the API origin. The first matching login inserts the enrollment marker, account and credential together. A lost acknowledgment can be resolved by signing in again with the same password. An existing account uses only its current database credential. No reset or public registration is available. Login never prepares or arms a call.

### One operator approval on Render Free

1. Ask the owner to enter the verified number, consent and select **Prepare test**. This inserts one PREPARED row and makes no call. It expires at the earlier of 15 minutes from preparation or the enrollment deadline. The window cannot be extended. During calling hours (07:00 through 23:59 India time), allow more than 75 seconds remaining to approve and start.
2. In the authenticated [Cloudflare D1 console](https://developers.cloudflare.com/d1/sql-api/sql-statements/) verify the exact service database and live accepted SHA. Run [owner-approve.sql](owner-approve.sql) once, replacing only `<40-hex>` with that independently accepted SHA. Require exactly one returned ARMED row with that SHA and the unchanged expiry. No row, uncertain receipt or mismatch means stop and reconcile privately. No server command, browser action, deploy or restart can approve.
3. After explicit approval the owner re-enters the number, consents and presses **Call me once**. A rejected dial, missed call, timeout, lost response or restart never refunds the attempt. Never retry an uncertain call. **Stop test permanently** works even before preparation or approval. Hang up directly on the phone as well. A stop cannot recall an in-flight request.

## Disarm after every outcome, including rollback

1. Run [owner-disarm.sql](owner-disarm.sql) on that database even if the API is down. Require one returned STOPPED row. It is safe to repeat. Verify independently with the read-only query below. Require a single true result. Confirm provider termination and zero active signaling sessions separately. Leave the service isolated on any uncertainty.

   ```sql
   SELECT EXISTS(SELECT 1 FROM owner_call WHERE id=1 AND state='STOPPED'
     AND binding='' AND release_sha='' AND expires=0 AND attempt IS NULL) AS stopped;
   ```

2. **Restore saved service settings explicitly.** Remove owner mode, limits attestation, owner ID, destination, enrollment email, verifier and deadline. Restore the previously reviewed service-scoped provider settings and pin. Check inherited groups for conflicts, shared voice and registration disabled, and auto-deploy off. [Image rollback](https://render.com/docs/rollbacks) does not reset saved settings. Normal startup on this candidate refuses leftover enrollment settings.
3. Apply the restored configuration to the approved normal revision. Verify serving SHA, durable STOPPED state, restored scheduler, disconnected voice, absent owner page and recorded demo. Never delete the enrollment marker or test grant.
