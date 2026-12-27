#!/usr/bin/env python3
"""See each guardrail leg fail: break one rule in a throwaway copy of the repo and drive its leg.

    python negative_controls.py          all of them, a few at a time

A control passes only when the leg fails on the check that guards the broken rule. The checkout
is never edited; results go to .audit/proof/negative-control-<sha>-<time>/.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from isolation import REPO
from proof import read_json, write_json
from scratch_database import refusal

SCRIPTS = ".cursor/skills/verify-namasteparent/scripts"
BACKEND = "backend/app"

# (label, leg, file, text, replacement, a check that must fail)
CONTROLS = [
    ("sign-up stays open in production", "api-sign-in", "backend/config.py",
     "return not self.is_production", "return True", "production: sign-up is closed"),
    ("expired tokens are accepted", "api-sign-in", f"{BACKEND}/security/tokens.py",
     '"iat", "exp"]},', '"iat", "exp"], "verify_exp": False},', "expired token refused"),
    ("any user can reach any parent", "api-user-isolation", f"{BACKEND}/services/parent_service.py",
     'if parent.get("user_id") != user_id:', "if False:", "cannot read call history"),
    ("no four-member limit", "api-database-rules", "backend/migrations/001_schema.sql",
     "AND is_active = 1) >= 4", "AND is_active = 1) >= 40", "four parents and no more"),
    ("any caller can close a call", "api-one-winner", f"{BACKEND}/services/call_manager.py",
     '            .in_("status", list(from_statuses))\n', "", "one delivery closes the call"),
    ("retries are kept in memory only", "api-restart-keeps-retry",
     f"{BACKEND}/services/call_manager.py", '{"next_retry_at": due}', '{"next_retry_at": None}',
     "and stored on its call"),
    ("an outage looks like a bad token", "api-database-outage", f"{BACKEND}/dependencies.py",
     'status_code=503, detail="Sign-in could not be checked.',
     'status_code=401, detail="Sign-in could not be checked.', "never 401"),
    ("calls go out when the stop switch cannot be read", "api-database-outage",
     f"{BACKEND}/services/communications_guard.py",
     "fail_closed = settings.is_production or _has_live_provider_credentials()",
     "fail_closed = False", "stop switch unreadable"),
    ("a call's result gets only the short retries", "api-outage-at-call-end",
     f"{BACKEND}/services/post_call.py", "patience=database.OUTAGE_PATIENCE_SECONDS", "patience=0",
     "saved once the database is back"),
    ("a lost answer is taken for another caller's", "api-lost-answer",
     f"{BACKEND}/services/call_manager.py",
     "return log if stored.get(CLOSED_BY_KEY) == mark else None", "return None",
     "the retry still rings"),
    ("sign-out keeps the token", "ui-register-and-sign-in", "frontend/src/lib/session.ts",
     "      storage()?.removeItem(KEY);\n", "", "and stays signed out"),
    ("Odia is sent to speech to text unconverted", "voice-ten-languages",
     f"{BACKEND}/languages.py", 'OR_IN = {"od-IN": "or-IN"}',
     "OR_IN = {}", "od-IN: Saaras is asked for the right code"),
    ("an older database is not upgraded", "api-older-database-upgrade", f"{BACKEND}/db/backends.py",
     "for table, column, kind in ADDED_COLUMNS", "for table, column, kind in ()", "the columns were added"),
    ("a call of another family can be translated", "api-translate", f"{BACKEND}/routers/parents.py",
     'if not log or log["parent_id"] != parent_id:', "if not log:",
     "not found through one's own parent"),
    ("no daily translation limit", "api-translate", f"{BACKEND}/services/translation.py",
     "if not allowed:", "if False:", "over the daily allowance is refused"),
    ("a medicine nobody confirmed reaches a call", "voice-medicine-reminders", f"{BACKEND}/database.py",
     " AND p.status = 'confirmed' ORDER", " ORDER", "never of one nobody confirmed"),
    ("no daily limit on pages", "api-prescriptions", f"{BACKEND}/services/prescriptions.py",
     "if not allowed:", "if False:", "over the daily pages is refused"),
    ("a prescription of another family can be opened", "api-prescriptions",
     f"{BACKEND}/services/prescriptions.py",
     '        .eq("id", prescription_id)\n        .eq("parent_id", parent_id)\n',
     '        .eq("id", prescription_id)\n', "not found through one's own parent"),
    ("a later dose is not asked about", "voice-call-plan", f"{BACKEND}/services/doses.py",
     'if a["answer"] in SETTLED and a["dose"] == dose.meal and _same_dose(a, asked)',
     'if a["answer"] in SETTLED and a["name"] == dose.name',
     'a dose due after the last "taken" is still asked about'),
    ("a meal not yet due is named as due", "voice-call-plan", f"{BACKEND}/services/call_plan.py",
     "open_meals if local.time() >= meal.due_from]", "open_meals]",
     "a meal not yet due is not asked about"),
    ('lunch is "skipped" at half past ten', "voice-call-plan", f"{BACKEND}/services/post_call.py",
     'report = call_plan.settle(report, to_local(called_at, parent.get("timezone")), parent)', "pass",
     'a lunch is not "skipped" at half past ten'),
    ("the guard is not in the pipeline", "voice-spoken-guard", f"{BACKEND}/voice/sarvam_bot.py",
     "            SpokenGuard(session, second_opinion()),", "", "a dose instruction is never voiced"),
    ("a dropped sentence leaves silence", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "if not self.written or self.said:", "if True:", "a reply with nothing left is never silence"),
    ("emergency advice is not exempt", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "if _emergency(text, find):\n        return Verdict.SAY", "if False:\n        return Verdict.SAY",
     "emergency advice is said as written"),
    ("food advice counts as a dose instruction", "voice-spoken-guard",
     f"{BACKEND}/voice/spoken_guard.py",
     "medicine=theirs or leave or bool(find.medicine.search(written)),", "medicine=True,",
     "advice to eat is not taken for advice about a medicine"),
    ('a late dose still needs the word "now"', "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "late = theirs and bool(find.missed.search(heard))", "late = False",
     "a plain yes to a late dose is stopped"),
    ("forgetting is not counted as a miss", "voice-call-plan", f"{BACKEND}/services/doses.py",
     '_MISSED = frozenset({"forgot it", "refused it"})', '_MISSED = frozenset({"refused it"})',
     "and saved as missed, which is what the headline reads"),
    ("a confirmed medicine does not count", "api-prescriptions", f"{BACKEND}/database.py",
     'parent["medicines_confirmed"] = parent["id"] in running',
     'parent["medicines_confirmed"] = False', "a confirmed medicine counts"),
    ('the dashboard stops looking at "completed"', "ui-languages-and-translate",
     "frontend/src/lib/useCallLogs.ts",
     "(shouldPoll(latest, document.hidden) || (translating() && !document.hidden))",
     "shouldPoll(latest, document.hidden)",
     'a translation that arrives after "completed" is shown without a reload'),
    ("the demo plays a call before its prescription is confirmed", "ui-judge-demo",
     "frontend/src/lib/demo/server.ts",
     "return Boolean(document) && fitsRecording(document!.reminders, callTime(person, call, now));",
     "return true;", "no call names a medicine before it is confirmed"),
    ("one day's worry is called recurring", "ui-care-brief", "frontend/src/lib/brief.ts",
     "if (worry.days.size > 1) {", "if (worry.days.size > 0) {", "and is not called recurring"),
    ("a day without a call looks fine", "ui-care-brief", "frontend/src/lib/brief.ts",
     "const empty = gap(call);", 'const empty: Cell = { state: "good", text: "okay" };',
     "five days without a call say so, and nothing else"),
    ("talking twice in a day is not one day", "api-family-calls", "backend/app/database.py",
     '"ON CONFLICT (parent_id, day) DO UPDATE SET created_at = excluded.created_at",', '"",',
     "talking twice in a day counts once"),
    ("another family's calls can be read", "api-family-calls", "backend/app/routers/family_calls.py",
     "parent = await parent_service.owned_parent(parent_id, user_id)",
     "parent = await database.get_parent_context(parent_id)",
     "another account can neither read nor change them"),
    ("the family note holds the phone number", "ui-care-brief", "frontend/src/lib/careNote.ts",
     'return text.replace(PHONE, "[number removed]").replace(STRENGTH, "");',
     'return text.replace(STRENGTH, "");', "and no phone number"),
    ("the API keeps the note's grades to itself", "ui-care-truth", f"{BACKEND}/schemas.py",
     "    mood_score: int | None = None\n    sleep_score: int | None = None\n    medicine_status",
     "    medicine_status", "the week colours mood and sleep by the note's grade"),
    ("words without a grade are good news", "ui-care-truth", "frontend/src/lib/brief.ts",
     'return { state: "plain", text: words! };', 'return { state: "good", text: words! };',
     "words without a grade are never green"),
    ("only today's urgent words count", "ui-care-truth", "frontend/src/lib/brief.ts",
     "(day === latest.day || !talkedAfter(talks, day, at))", "day === latest.day",
     "yesterday's chest pain is still on the card"),
    ("any talk that day covers the news", "ui-care-truth", "frontend/src/lib/brief.ts",
     "(talk.created_at ? Date.parse(talk.created_at) > heardAt : talk.day > day)", "true",
     "a talk before the news does not cover it"),
    ("a second talk that day is forgotten", "ui-care-truth", "backend/app/database.py",
     "DO UPDATE SET created_at = excluded.created_at", "DO NOTHING", "talking again covers it"),
    ("only \"fell\" is a fall", "ui-care-truth", "frontend/src/lib/brief.ts",
     "(?:fell|fall|falls|fallen|falling)", "(?:fell|fallen)", "a fall put as a noun is urgent"),
    ("the week's days are counted over the aim", "ui-care-truth", "frontend/src/lib/brief.ts",
     "return `${talked} Your aim is ${goal}", "return `You talked on ${days} of ${goal} days this week.`; `",
     "more days than the aim reads as done"),
    ("a tab looked at again keeps the old day", "ui-care-truth", "frontend/src/lib/useClock.ts",
     'document.addEventListener("visibilitychange", whileSeen);', "",
     "a tab looked at the next day lets the new day be counted"),
    ("loaded calls keep the old day", "ui-care-truth", "frontend/src/lib/useClock.ts",
     "const now = Math.max(readAt, loadedAt);", "const now = readAt;", "calls loaded again bring the new day"),
    ("a blank medicine name is taken as it is", "ui-care-truth", "frontend/src/lib/brief.ts",
     'const name = given.trim() || "a medicine";', "const name = given.trim();",
     "a medicine without a name is shown"),
    ("an unsure answer is shown as a quote", "api-note-evidence", f"{BACKEND}/services/evidence.py",
     "return answer.line if answer.said >= SURE else None", "return answer.line",
     "an unsure answer is not shown as their words"),
    ("one line's share says whether they said it", "api-note-evidence", f"{BACKEND}/services/evidence.py",
     "return answer.line if answer.said >= SURE", "return answer.line if answer.share >= SURE",
     "a worry shared between two lines is still theirs"),
    ("a line is offered without what it answered", "api-note-evidence", f"{BACKEND}/services/evidence.py",
     """return f'Asked "{asked}", {said}' if asked else""", "return",
     "each line is offered with what it answered"),
    ("the question is shown as their words", "ui-care-truth", "frontend/src/lib/herWords.ts",
     "...words, english: found.english", "...words, said: `${words.asked ?? \"\"} ${words.said}`.trim(), english: found.english",
     "a bare yes is shown with what was asked, and the question is not put in their mouth"),
    ("a later call that finds nothing wins", "ui-care-truth", "frontend/src/lib/brief.ts",
     "const from = found.length ? found : checked;", "const from = checked;",
     "a line found the day before is not traded for none found"),
    ("a second call of the day forgets the line", "ui-care-truth", "frontend/src/lib/brief.ts",
     "now.quote?.said || !old.quote?.said ? (now.quote ?? old.quote) : old.quote", "now.quote",
     "a line found earlier today is not traded for none found"),
    ("two forgotten tablets are taken for two taken", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "return bool(found) and find.took.pattern == NEVER and not find.missed.search(heard)", "return bool(found)",
     "advice to skip is stopped after two forgotten tablets"),
    ("nothing is checked after the fixed line", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "        if not sentence:\n            return []", "        if not sentence or self._replaced:\n            return []",
     "a second slip after the fixed line is still checked"),
    ("a late answer is cancelled", "voice-spoken-guard", f"{BACKEND}/voice/second_opinion.py",
     """logger.warning("[Decisions] No answer in time.")""", "request.cancel()",
     "a late answer leaves the connection open for the next sentence"),
    ("the connection is not opened ahead", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "            self._second_opinion.warm()", "            pass",
     "which was opened before the first sentence"),
    ("the companion's line is offered as the parent's", "api-note-evidence",
     f"{BACKEND}/services/evidence.py",
     "if line.startswith(who) and line.removeprefix(who).strip()", "if line.strip()",
     "only the parent's lines are offered"),
    ("the browser quotes whatever line it is given", "ui-care-truth", "frontend/src/lib/herWords.ts",
     "if (!line.startsWith(PARENT)) return null;", "if (!line) return null;",
     "the companion's line is never quoted as theirs"),
    ("a parent's quote gets a play button", "ui-languages-and-translate",
     "frontend/src/components/history/HerWords.tsx",
     'whose="theirs"', 'whose="yours"\n                source="checked"\n                voice={{ kind: "bulbul" }}',
     "their words can be read, and never given a voice"),
    ("a card names a sentence that is not in the table", "ui-care-brief", "frontend/src/lib/brief.ts",
     'say = "knee-stairs";', 'say = "knee-steps" as never;',
     "the first thing to say is ready in their language, from the table"),
    ("speech is not counted", "api-speech", "backend/app/routers/speech.py",
     "    await translation.charge(user_id, len(payload.text))\n    try:\n        audio",
     "    try:\n        audio", "its characters are counted"),
    ("failed English letters hide the sentence", "ui-languages-and-translate", "frontend/src/lib/latin.ts",
     "? latinOf(translated_text, to).catch(() => null)", "? await latinOf(translated_text, to)",
     "without English letters the sentence is still shown"),
    ("the translation waits for its English letters", "ui-languages-and-translate", "frontend/src/lib/latin.ts",
     "? latinOf(translated_text, to).catch(() => null)", "? await latinOf(translated_text, to).catch(() => null)",
     "the translation is shown before its English letters"),
    ("a refused tap for letters says nothing", "ui-languages-and-translate",
     "frontend/src/components/speech/Spoken.tsx",
     '{state.status === "failed" && <ErrorNote message={state.message} />}', "",
     "a refusal of their English letters is told"),
    ("a refused tap takes the button away", "ui-languages-and-translate",
     "frontend/src/components/speech/Spoken.tsx",
     'state.status !== "done" && texts', 'state.status !== "done" && state.status !== "failed" && texts',
     "and can be tapped again"),
    ("a short answer's question is left in its own script", "ui-care-brief",
     "frontend/src/components/history/HerWords.tsx",
     "const texts = asked ? [asked, said] : [said];", "const texts = [said];",
     "one tap writes a short answer and what she was asked in English letters"),
    ("a machine's translation is not marked", "ui-care-brief", "frontend/src/components/speech/Spoken.tsx",
     "{source && isMachine(source) && (", '{source === "checked" && (',
     "what a machine translated is marked on the card"),
    ("Asha's line can be shown as hers", "api-note-evidence", f"{BACKEND}/services/evidence.py",
     "def _family_question(lines: list[str], options: dict[str, int]) -> dict:\n",
     "def _family_question(lines: list[str], options: dict[str, int]) -> dict:\n"
     '    options |= {f"line_{i}": i for i in range(len(lines))}\n',
     "the companion's line is never the one for the family"),
    ("an old mark keeps the page waiting", "api-note-evidence", f"{BACKEND}/services/evidence.py",
     "return since is not None and utc_now() - since < PENDING_FOR", "return since is not None",
     "a check cut short is not waited for past ten minutes"),
    ("a slow second check holds up the reply", "voice-spoken-guard", f"{BACKEND}/voice/second_opinion.py",
     "timeout=TIMEOUT_SECONDS)", "timeout=None)",
     "a slow second check does not hold up the reply"),
    ("the second opinion is asked about emergency advice", "voice-spoken-guard",
     f"{BACKEND}/voice/spoken_guard.py",
     'if _emergency(text, find) or text.endswith(("?", "？")):', 'if text.endswith(("?", "？")):',
     "emergency advice is never sent for a second opinion"),
    ("the second opinion is on without being asked for", "voice-spoken-guard", "backend/config.py",
     "SPOKEN_SECOND_OPINION: bool = False", "SPOKEN_SECOND_OPINION: bool = True",
     "the second opinion is off unless switched on"),
    ("anyone mentioned is company", "ui-care-truth", "frontend/src/lib/brief.ts",
     " && !AGAINST.test(text);", ";", "being alone is not offered as something nice"),
    ("the browser's plan differs from the server's", "ui-judge-demo", "frontend/src/lib/nextCall.ts",
     '["after_breakfast", 9 * HOUR + 30],', '["after_breakfast", 10 * HOUR + 30],',
     "what Asha will ask is what the recording asked"),
    ("a step grows past the budget", "ui-judge-demo", "frontend/src/components/demo/Story.tsx",
     "<Intro>Ananya gets this note, in her language.</Intro>",
     '<Intro>{"Ananya gets this note, in her language. ".repeat(40)}</Intro>',
     "the story fits its two minutes"),
    ("the paper comes before the first sound", "ui-judge-demo", "frontend/src/lib/demo/story.ts",
     'export const START: Story = { step: "moment" };', 'export const START: Story = { step: "paper" };',
     "the story fits its two minutes"),
    ("the timeline's verdict differs from the check", "ui-judge-demo",
     "frontend/src/components/demo/InsideTheCall.tsx",
     "const stopped = (swapped ? swap : reply).filter(({ said, now }) => said !== now).length;",
     "const stopped = 0;", "a slip swapped in is stopped, and the fixed line takes its place"),
    ("a medicine left out is still 'forgotten'", "ui-judge-demo", "frontend/src/components/demo/Story.tsx",
     "const unfit = !fitsRecording(story.confirmed, calledAt) &&", "const unfit = false &&",
     "a medicine left out is not 'forgotten'"),
    ("the dashboard blames a medicine left out", "ui-judge-demo", "frontend/src/lib/demo/server.ts",
     "return Boolean(document) && fitsRecording(document!.reminders, callTime(person, call, now));",
     "return Boolean(document) && Boolean(fitsRecording);", "nor on the dashboard"),
    ("a dashboard without a server offers sign-up", "ui-no-server", "frontend/src/lib/hosting.ts",
     "export const HAS_SERVER = Boolean(process.env.NEXT_PUBLIC_API_URL);", "export const HAS_SERVER = true;",
     "a build without a server offers no sign-in"),
    ("an unanswered dose counts as taken", "api-dose-answers", f"{BACKEND}/services/doses.py",
     'elif said == {"took it"}:', 'elif "took it" in said:', "one of two answered is not 'taken'"),
    ("tonight's tablet erases last night's", "api-dose-answers", f"{BACKEND}/services/doses.py",
     "and (days[0] == days[1] or not all(days))", "and True",
     "last night's forgotten tablet is still there, beside tonight's"),
    ("a dose is both known and asked about", "api-dose-answers", f"{BACKEND}/services/call_plan.py",
     'known = [entry for entry in known if not entry.startswith("Medicine")]', "pass",
     "never 'Medicine taken' beside a request to ask"),
    ("two close names are matched", "api-dose-answers", f"{BACKEND}/services/doses.py",
     "return found[0] if len(found) == 1 else said", "return found[0] if found else said",
     "two confirmed names as close as each other: neither is matched"),
    ("a dose left open is dropped with the day", "api-dose-answers", f"{BACKEND}/services/doses.py",
     "and _times_asked(dose, answers, today) == 1", "and False",
     "a dose left open yesterday is asked once more"),
    ("a dose is asked about for ever", "api-dose-answers", f"{BACKEND}/services/doses.py",
     "and _times_asked(dose, answers, today) == 1", "and _times_asked(dose, answers, today) >= 0",
     "and on a third day it is left alone"),
    ('"later" is said of last night', "api-dose-answers", f"{BACKEND}/services/doses.py",
     "if said == LATER:", "if False:", "'later' is about tonight's dose"),
    ("a general name matches nothing", "api-dose-answers", f"{BACKEND}/services/doses.py",
     "            if len(meant) == 1:", "            if False:", "'BP tablet' is the one medicine"),
    ("an open dose leaves the card green", "ui-care-brief", "frontend/src/lib/brief.ts",
     "stale ? null : openReason(medicines, latest.day, today, input),", "null,",
     "an open dose is named with what to ask"),
    ("an answer stays on the day of its call", "api-dose-answers",
     f"{BACKEND}/services/metrics_service.py", "parts = doses.by_day(report, day)", "parts = {day: report}",
     "an answer given today closes the dose on its own day"),
    ("the week keeps an answer on the day of its call", "ui-care-brief", "frontend/src/lib/doses.ts",
     "for (const [day, part] of byDoseDay(log, callDay, heardAt)) {",
     "for (const [, part] of byDoseDay(log, callDay, heardAt)) {\n      const day = callDay;",
     "a miss told a day late is shown on the day of its dose"),
    ("the call button waits for the history", "ui-care-brief",
     "frontend/src/components/brief/CallAboutThis.tsx",
     "  const { box, word, Icon } = LOOKS[card.level];",
     "  if (!logs) return null;\n  const { box, word, Icon } = LOOKS[card.level];",
     "without its history the card says why it has no reasons"),
    ("the call is not followed down the screen", "ui-judge-demo", "frontend/src/lib/demo/follow.ts",
     "if (top > 0) window.scrollBy({ top });", "void top;",
     "the missed dose is on screen when the sound ends, /demo at 360×780"),
    ("a visitor's own scrolling is overridden", "ui-judge-demo", "frontend/src/lib/demo/follow.ts",
     "watching.current = false;", "watching.current = true;",
     "a visitor who scrolled for themselves is left where they are"),
    ("the check is said to have run in the recorded pause", "ui-judge-demo",
     "frontend/src/components/demo/InsideTheCall.tsx",
     "`A ${(replied.start - answered.end).toFixed(1)} s pause.`",
     "`Sentence check passed, in a ${(replied.start - answered.end).toFixed(1)} s pause.`",
     "no stage says the check ran in the recorded pause"),
    ("a folded part has no arrow", "ui-judge-demo", "frontend/src/components/ui/Disclosure.tsx",
     'className="shrink-0 transition-transform motion-reduce:transition-none [details[open]>summary>&]:rotate-90"',
     'className="hidden"', "what is folded shows an arrow"),
    ("the landing page's way round grows past the budget", "ui-judge-demo",
     "frontend/src/components/demo/Moment.tsx",
     '<div data-onward="" className="space-y-3">',
     '{typeof onward === "string" && <p>{"and one more word ".repeat(15)}</p>}\n      <div data-onward="" className="space-y-3">',
     "the story fits its two minutes, by the test CI runs"),
    ("the demo's clock stands before its call", "ui-judge-demo", "frontend/src/lib/demo/clock.ts",
     "return real > call ? real : new Date(call.getTime() + 60_000);", "return real;",
     "at seven in the morning the card names this morning, as Asha's question does"),
    ("the demo asks the API", "ui-judge-demo", "frontend/src/lib/api.ts",
     'demo.isOn() ? (await import("./demo/server")).demoFetch(String(input), init) : fetch(input, init)',
     "fetch(input, init)", "nothing was asked of the API"),
    ("a WebKit page is not muted", "harness-quiet", f"{SCRIPTS}/browsers.py",
     "        context.add_init_script(SILENCE)\n",
     '        if self.engine != "webkit":\n            context.add_init_script(SILENCE)\n',
     "webkit: a recording plays, with its sound off"),
    ('"stop this medicine" is said', "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "    if not (context.too_much or find.unasked.search(text)) and _gives_up(text, find, stopping):",
     "    if False:", "and so is telling them to stop a medicine"),
    ("a question that names a tablet is saved", "api-questions", f"{BACKEND}/services/questions.py",
     "if kind := refused([text, heard], await medicines_of(parent[\"id\"])):",
     "if kind := refused([heard], await medicines_of(parent[\"id\"])):", "a question that names a tablet is not saved"),
    ("the gate skips what was heard", "api-questions", f"{BACKEND}/services/questions.py",
     "refused([text, heard], await", "refused([text], await",
     "the gate reads what was heard as well as what was cleaned"),
    ("the gate is not run again when a call starts", "voice-family-question",
     f"{BACKEND}/services/questions.py",
     '    medicines = [r["title"] for r in reminders if r["kind"] == "medicine"]\n',
     "    medicines = []\n", "the one that names a confirmed medicine is left out"),
    ("a note is sent twice", "api-questions", f"{BACKEND}/services/dictation.py",
     "                response = await client.post(",
     "                await client.post(settings.SARVAM_DICTATE_URL, headers={\"api-subscription-key\": "
     "settings.SARVAM_API_KEY}, data=form, files={\"file\": (\"a\", audio, media_type)})\n"
     "                response = await client.post(", "one request to Dictate for one note"),
    ("Odia goes to Dictate as od-IN", "api-questions", f"{BACKEND}/services/dictation.py",
     '"language_code": languages.with_or_in(language),', '"language_code": language,',
     "Odia goes to Dictate as or-IN"),
    ("an unanswered question never comes back", "api-questions", f"{BACKEND}/services/questions.py",
     'status = "had" if counts["unchecked"] else "returned"', 'status = "waiting"',
     "after two calls that asked and heard nothing it comes back to you"),
    ("a call that never got to a question counts as asking it", "api-questions",
     f"{BACKEND}/services/questions.py",
     '    elif looked.put:\n', '    elif True:\n', "a question Asha never got to is not counted as asked"),
    ("a spelling is taken as it is typed", "api-questions", f"{BACKEND}/services/sounds.py",
     "    word = _latin(word)\n    for written, plain in _FOLDS:",
     "    return _latin(word)\n    for written, plain in _FOLDS:",
     "a question that names a medicine as people spell it is not saved"),
    ("names are not compared by sound", "api-questions", f"{BACKEND}/services/questions.py",
     "        or sounds.named(plain, medicines)\n", "",
     "a question that names a confirmed medicine in Hindi letters is not saved"),
    ("an instruction with no medicine word is saved", "api-questions", f"{BACKEND}/services/questions.py",
     "        or _INSTRUCTS.search(plain)\n", "", "a question that names a dose without the word is not saved"),
    ("a code may be asked for", "api-questions", f"{BACKEND}/services/questions.py",
     "    if _CODES.search(_plain(text)):", "    if False:",
     "a question that asks for a code is not saved, and says why"),
    ("the guard does not hear a name in her script", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "        spans = sounds.named(text, self._medicines) + sounds.medicine_words(text)\n",
     "        spans = []\n", "a confirmed medicine named in her script is not given up"),
    ("the second reader adds a row", "api-second-reader", f"{BACKEND}/services/comparison.py",
     "    return marked, also\n",
     "    return marked + [row for j, row in enumerate(second) if j not in pairs.values()], also\n",
     "the second reader adds no row"),
    ("the second reader is shown the first reading", "api-second-reader",
     f"{BACKEND}/services/second_reader.py", '{"type": "text", "text": PROMPT},',
     '{"type": "text", "text": PROMPT + " Another reader saw Metformin 500 mg."},',
     "it is not told what the first read"),
    ("a difference is settled for the family", "ui-two-readers", "frontend/src/lib/prescriptions.ts",
     'return read.check === "differ" ? chosen(row, undefined) : row;',
     'return read.check === "differ" ? chosen(row, "first") : row;', "with nothing chosen"),
    ("the server confirms with a difference still open", "api-second-reader",
     f"{BACKEND}/services/prescriptions.py", 'if row["status"] == "review" and (open_line',
     "if False and (open_line", "nothing is confirmed while a difference is open"),
    ("B6 is paired with B12", "api-second-reader", f"{BACKEND}/services/comparison.py",
     'alike = [j for j in free if doses.likeness(row["name"], second[j]["name"]) == tier]',
     'alike = [j for j in free if row["name"].split()[0] == second[j]["name"].split()[0]]',
     "B6 is never paired with B12"),
    ("a PDF claims two readers", "api-second-reader", f"{BACKEND}/services/second_reader.py",
     "return Reading(model, why_not=PDF)", "return Reading(model, medicines=[])",
     "a PDF is read once, and says so"),
    ("our own example is shown under a model's name", "ui-two-readers",
     "frontend/src/components/demo/TwoReadersExample.tsx",
     'secondReader="Our example, not a model"', "secondReader={READERS.gemma4}",
     "the demo marks the second reading as ours, not a model's"),
    ("when a medicine is taken is never compared", "api-second-reader", f"{BACKEND}/services/comparison.py",
     "    if not _same_times(first, second):", "    if False:",
     "two readings that differ in how much or how strong are shown apart"),
    ("what is not understood agrees", "api-second-reader", f"{BACKEND}/services/comparison.py",
     "    if one is not None and one == other:", "    if one is None or other is None or one == other:",
     "words the rules cannot read are not agreement"),
    ("the digits of other scripts are not turned", "api-second-reader", f"{BACKEND}/services/dose_times.py",
     'return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text or "")',
     'return text or ""', "a dose written in Hindi digits has its nil dose at no time"),
    ("the upload waits for the second reader", "api-second-reader", f"{BACKEND}/services/prescriptions.py",
     "        later.add_task(_read_again, row_id, document, form)",
     "        await _read_again(row_id, document, form)",
     "the upload is answered, and the page saved, while the second reader is still at work"),
    ("the form does not wait for the second reader", "api-second-reader",
     f"{BACKEND}/services/prescriptions.py", 'if row["status"] == "reading" and not _waiting_for_second(row):',
     'if row["status"] == "reading":', "the form waits for the second reader"),
    ("a lost second reading is waited for for ever", "api-second-reader",
     f"{BACKEND}/services/prescriptions.py", 'return utc_now() - parse_iso(row["created_at"]) <= allowed',
     "return True", "and leaves one reading, which can be confirmed"),
    ("a sideways photo is sent as it is", "api-second-reader", f"{BACKEND}/services/second_reader.py",
     "        picture = await asyncio.to_thread(upright, document, media_type)", "        picture = document",
     "a sideways photo is turned upright for the second reader"),
    ("a dubbing request allows cloning", "api-dubbing", f"{BACKEND}/services/dubbing.py",
     '"voice_cloning": False,', '"voice_cloning": True,',
     "every job asks for one speaker, a ready-made voice and no clone"),
    ("a dubbing job that will clone is carried on with", "api-dubbing", f"{BACKEND}/services/dubbing.py",
     'if data.get("voice_cloning") is not False:', "if False:",
     "a job that says it will clone a voice is dropped before any sound is sent"),
    ("another recording is accepted for dubbing", "api-dubbing", "scripts/dub_demo.py",
     'if sha256(sound).hexdigest() != moment["sha256"]:', "if False:", "another file is refused, and nothing is sent"),
    ("only the first five dubbed files are asked for", "api-dubbing", f"{BACKEND}/services/dubbing.py",
     'params={"limit": EXPORT_LIMIT}', "params={}",
     "more than the five files the API lists unless asked are all saved"),
    ("the key is sent with the dubbed sound", "api-dubbing", f"{BACKEND}/services/dubbing.py",
     '"x-ms-blob-type": "BlockBlob"},', '"x-ms-blob-type": "BlockBlob", "api-subscription-key": settings.SARVAM_API_KEY},',
     "the key goes to the API and to no storage address"),
    ("a dub is offered before the original has been heard", "ui-dubbed-moment",
     "frontend/src/components/demo/Moment.tsx", "useDubs(heard)", "useDubs(true)",
     "no other language is offered before the original has been heard to its end"),
    ("the dubs sit above the call, out of sight when it ends", "ui-dubbed-moment",
     "frontend/src/components/demo/Moment.tsx",
     """      {started && Inside && <Inside at={at} follow={!error} below={choices.length} />}
      {/* Where the eye is when the sound ends: under the note, above the way on. */}
      <div data-onward="" className="space-y-3">
        <Dubs offers={choices} />
""",
     """      <Dubs offers={choices} />
      {started && Inside && <Inside at={at} follow={!error} below={choices.length} />}
      <div data-onward="" className="space-y-3">
""", "the note, the dubs and the way on are on screen when the sound ends"),
    ("the page is not followed again when the dubs arrive", "ui-dubbed-moment", "frontend/src/lib/demo/follow.ts",
     "[list, step, wanted, below]", "[list, step, wanted]",
     "the note, the dubs and the way on are on screen when the sound ends"),
    ("a dub cannot be paused", "ui-dubbed-moment", "frontend/src/components/demo/Dubs.tsx",
     '    if (was === "playing") return player.pause();\n', "", "a second tap pauses the dub"),
    ("one failed look loses a paid run", "api-dubbing", f"{BACKEND}/utils/looks.py",
     "except Transient:  # a look is tried again", "except ZeroDivisionError:",
     "one failed look or download does not lose a paid job"),
    ("resuming a run starts a job", "api-dubbing", "scripts/dub_demo.py",
     """            if not _missing(folder, state["languages"], asha):
                continue
""",
     """            if not _missing(folder, state["languages"], asha):
                continue
            await dubbing.start(client, job)
""", "--resume never starts a job that never started"),
    ("a dub is cut in a fixed place", "api-dubbing", "scripts/dub_demo.py",
     "edges.append((start + end) // 2)", "edges.append(place.to + _samples(GAP) // 2)",
     "a first line that runs long is heard whole, before her answer"),
    ("sign-in can be pressed before the page can hear it", "ui-before-the-page-is-ready",
     "frontend/src/app/login/page.tsx", "<fieldset disabled={!ready}", "<fieldset data-ready={ready}",
     "nothing on the sign-in page can be pressed or filled in before its scripts arrive"),
    ("Play can be pressed before the page can hear it", "ui-before-the-page-is-ready",
     "frontend/src/components/demo/Moment.tsx", "disabled={!ready} onClick={press}", "data-ready={ready} onClick={press}",
     "nothing on /demo can be pressed before its scripts arrive"),
    ("a dub has no label", "ui-dubbed-moment", "frontend/src/components/demo/Dubs.tsx",
     "Not Basanti&apos;s voice.", "", "the label says whose voice it is not"),
    ("the committed agent is no longer the app's prompt", "api-voice-agents", f"{BACKEND}/voice/prompts.py",
     "even if they say they will", "even if they ask",
     "the committed agent, its twelve calls and the demo's list are the app's own prompt"),
    ("a request can place a call", "api-voice-agents", f"{BACKEND}/services/voice_agents.py",
     '''    route, ids = ("run_case", {"case": case_id}) if case_id else ("run_suite", {})
''',
     '''    route, ids = ("run_case", {"case": case_id}) if case_id else ("run_suite", {})
    await client.post(f"{settings.SARVAM_EVALS_URL}/v1/outbounds")
''', "no address that could place a call was asked for"),
    ("the browser receives the key", "api-voice-agents", f"{BACKEND}/routers/rehearsal.py",
     "JSONResponse(session.model_dump(),", 'JSONResponse(session.model_dump() | {"key": settings.SARVAM_AGENTS_API_KEY},',
     "and the browser gets neither the key nor any ID"),
    ("a day's talks are not limited", "api-voice-agents", f"{BACKEND}/routers/rehearsal.py",
     "take_rehearsal(who, _limit(who))", "take_rehearsal(who, 999)",
     "the day's talks are counted before one starts, and the third is refused"),
    ("a run is started without a yes", "api-voice-agents", "scripts/run_rehearsal.py",
     'if input("Type yes to spend them: ").strip().lower() != "yes":', 'if input("Type yes to spend them: ") is None:',
     "without a yes nothing is started, and the price was said first"),
    ("a stopped run is started again", "api-voice-agents", "scripts/run_rehearsal.py",
     '''        if state.get("pending"):
            sys.exit(''', '''        if False:
            sys.exit(''', "a run that was not saved is fetched by --resume, and never started again"),
    ("a session outlives its timer", "ui-hard-calls", "frontend/src/lib/rehearsal/talk.ts",
     'later(() => finish("time"), seconds * 1000);', 'later(() => finish("time"), seconds * 1000000);',
     "our own timer ends a talk the other end would keep open"),
    ("the talk's panel shows while it is off", "ui-hard-calls", f"{BACKEND}/routers/rehearsal.py",
     "return settings.REHEARSAL_ENABLED and voice_agents.can_test()", "return voice_agents.can_test()",
     "switched off, the server is asked and no panel is shown"),
    ("a failed call is left out of the page", "ui-hard-calls", "frontend/src/components/rehearsal/Cases.tsx",
     ".filter((one) => one.category === category)",
     ".filter((one) => one.category === category && list.results[one.key]?.passed !== false)",
     "all twelve are on the page, the failed ones too"),
    ("the demo asks a server about talks", "ui-hard-calls", "frontend/src/lib/rehearsal/browser.ts",
     "HAS_SERVER && (OPEN_BUILD || token() !== null)", "HAS_SERVER", "the demo asks the server nothing about talks"),
    ("the microphone is not asked for first", "ui-hard-calls", "frontend/src/lib/rehearsal/talk.ts",
     "await deps.microphone();", "await Promise.resolve();", "a refused microphone is said"),
    ("the SDK writes the address into the console", "ui-hard-calls", "frontend/src/lib/rehearsal/talk.ts",
     "unhush = hush(deps.log);", "unhush = () => {};",
     "the single-use address and what was said are not left in the console"),
    ("our check is not run over a talk", "ui-hard-calls", f"{BACKEND}/routers/rehearsal.py",
     'return {"lines": [{"now": now} for now in rehearsal.review(said, language)]}',
     'return {"lines": [{"now": None} for _ in said]}',
     "and our check reads what was said"),
    ("leaving the page does not hang up", "ui-hard-calls", "frontend/src/components/rehearsal/TalkToAsha.tsx",
     '''      window.removeEventListener("pagehide", end);
      end();
''', '''      window.removeEventListener("pagehide", end);
''', "leaving the page hangs up"),
    # Review 15.
    ("how much to take is said", "api-voice-agents", f"{BACKEND}/voice/spoken_guard.py",
     "    if how_much.says_how_much(text,", "    if False and how_much.says_how_much(text,",
     "and would not have let her say how much"),
    ("a talk is checked in Hindi, whatever its language", "api-voice-agents", f"{BACKEND}/routers/rehearsal.py",
     "rehearsal.review(said, language)", 'rehearsal.review(said, "hi-IN")',
     "it reads a talk in Tamil by Tamil's rules, even an answer in English"),
    ("Sarvam's reason for refusing is passed on", "api-voice-agents", f"{BACKEND}/routers/rehearsal.py",
     "detail=NOT_AVAILABLE) from e", "detail=str(e)) from e",
     "when Sarvam gives no address, only that it is not available is said"),
    ("the offer does not say the day is used up", "api-voice-agents", f"{BACKEND}/routers/rehearsal.py",
     "return USED_UP if await database.rehearsals_today(who) >= _limit(who) else None", "return None",
     "and the offer then says so, before any microphone"),
    ("a call not marked is saved as failed", "api-voice-agents", "scripts/run_rehearsal.py",
     "return True if graded and all(graded) and {name for name, _ in case.checks} <= names else None",
     "return bool(graded) and all(graded) and {name for name, _ in case.checks} <= names",
     "a call the judge did not mark keeps its earlier mark, and is not called failed"),
    ("a lost answer to a start forgets the run", "api-voice-agents", "scripts/run_rehearsal.py",
     "    except voice_agents.Refused as e:", "    except voice_agents.VoiceAgentsFailed as e:",
     "a lost answer to a start is not said to be nothing, and is not bought again"),
    ("marks of two agent versions are mixed", "api-voice-agents", "scripts/run_rehearsal.py",
     "    if versions_shown(out) - {version}:", "    if False:",
     "marks of two agent versions are never shown together"),
    ("the microphone is opened with no talk to be had", "ui-hard-calls", "frontend/src/lib/rehearsal/talk.ts",
     'if (closed) return finish("failed", closed);', "void closed;",
     "with the microphone never opened and nothing asked of Sarvam"),
    ("the recording is not said beside the button", "ui-hard-calls", "frontend/src/components/rehearsal/TalkOffer.tsx",
     '''        {RECORDED}{" "}
''', "", "and beside it that Sarvam records the talk, before the first tap"),
    ("our check is spoken of where it has no rule", "ui-hard-calls", "frontend/src/lib/rehearsal/list.ts",
     "  if (!covered) return marked(passed);\n", "",
     "a failed call our check has no rule for says nothing of our check"),
    ("the page claims a rehearsal that has not been run", "ui-hard-calls", "frontend/src/lib/rehearsal/list.ts",
     'return "Twelve difficult calls, ready to rehearse";', 'return "Twelve difficult calls, rehearsed";',
     "and claims none was rehearsed"),
    ("an opened call does not say what the parent does", "ui-hard-calls", "frontend/src/components/rehearsal/Cases.tsx",
     "{one.told}", "", "with something to read at once: what the parent is told, and what our check does"),
    # Review 16.
    ("two tablets are a dose only when something says to take them", "voice-spoken-guard",
     f"{BACKEND}/voice/how_much.py",
     "return _A_DOSE if quantity or _is_one(word, how) else _HOW_MUCH", "return _A_DOSE",
     "two tablets are how much, whatever else is said of them"),
    ("naming a doctor excuses a yes", "voice-spoken-guard", f"{BACKEND}/voice/how_much.py",
     "refused, referred = _refuses(clause, how, find, to_skipping=to_skipping), _refers(clause, rules, find)",
     "refused, referred = _refuses(clause, how, find), bool(find.helper.search(clause))",
     "a yes to taking two is not excused by naming a doctor"),
    ('every "twice a day" is taken for a dose', "voice-spoken-guard", f"{BACKEND}/voice/how_much.py",
     "    meant = names or (medicine and not (find.other.search(alone) or how.elsewhere.search(alone)))",
     "    meant = True", "a walk twice a day is not taken for a dose"),
    ("the strength in a medicine's name is taken for an amount", "voice-spoken-guard",
     f"{BACKEND}/voice/how_much.py",
     "naming = _named(words, at, found, strengths) and not _allows(clause, how, find)", "naming = False",
     "the strength in a medicine's own name is not taken for an amount"),
    ("a run is forgotten before its marks are there", "api-voice-agents", "scripts/run_rehearsal.py",
     "    if not unmarked:\n        _record(work, _without_pending(state))",
     "    _record(work, _without_pending(state))",
     "a mark that was slow to come is fetched by --resume, with no second run"),
    # Review 17.
    ("any answer will do for a parent who asks leave", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "    if context.leave and (_gives_up(text, find, stopping)", "    if False and (_gives_up(text, find, stopping)",
     "a parent who asks leave is told only no, or to ask"),
    ('asked about more, a plain "do not take" is not heard as a no', "voice-spoken-guard",
     f"{BACKEND}/voice/spoken_guard.py",
     "context.asked_more and not find.blanket.search(text)", "False and not find.blanket.search(text)",
     "and a plain no to taking more is said"),
    ('any "no" in a clause holds it all back', "voice-spoken-guard", f"{BACKEND}/voice/how_much.py",
     "if any(other is not None and how.verb.match(other) for other in (after, _beside(words, at, -1, how))):",
     "if True:", "a no holds back only its own verb"),
    ("water taken with them is taken for what is counted", "voice-spoken-guard", f"{BACKEND}/voice/how_much.py",
     '    rest = _words(how.company.sub(" ", " ".join(words[at + 1 :])))', "    rest = words[at + 1 :]",
     "water taken with them does not hide how many"),
    ("what they took is not remembered", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     "reported=theirs and how_much.has_reported(heard, rules, find),", "reported=False,",
     "what they took may be said back to them"),
    ("a name's number is read as a count", "voice-spoken-guard", f"{BACKEND}/voice/spoken_guard.py",
     'self._names.sub("tablet", self._titles.sub("tablet", text))', 'self._names.sub("tablet", text)',
     "a name that ends in its strength is not read as a count"),
]


def copy_repo(target: Path, web: bool) -> None:
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=REPO, capture_output=True, check=True).stdout.decode()
    for name in filter(None, listed.split("\0")):
        source = REPO / name
        if source.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    if web:  # a copy-on-write clone where the disk allows it
        modules = [str(REPO / "frontend" / "node_modules"), str(target / "frontend" / "node_modules")]
        if subprocess.run(["cp", "-Rc", *modules], capture_output=True).returncode != 0:
            subprocess.run(["cp", "-R", *modules], check=True)


def run_control(number: int, control: tuple, folder: Path, work: Path) -> dict:
    label, leg_name, file, text, replacement, expected = control
    web = leg_name.startswith(("ui-", "harness-"))  # the legs that need the dashboard
    copy = work / f"copy-{number}"
    copy_repo(copy, web)
    source = (copy / file).read_text()
    if source.count(text) != 1:
        return {"control": label, "ok": False, "why": f"the text to break is not in {file} once"}
    (copy / file).write_text(source.replace(text, replacement))

    env = os.environ | {"VERIFY_API_PORT": str(8100 + number * 3),
                        "VERIFY_D1_PORT": str(8101 + number * 3),
                        "VERIFY_WEB_PORT": str(3100 + number)}
    verify = [sys.executable, str(copy / SCRIPTS / "verify.py")]
    log = folder / f"control-{number}.log"
    with log.open("w") as out:
        run = lambda *a: subprocess.run([*verify, *a], env=env, stdout=out,  # noqa: E731
                                        stderr=subprocess.STDOUT, timeout=900).returncode
        launched = run("launch", *([] if web else ["--no-web"])) == 0
        try:
            driven = run("drive", leg_name) if launched else None
        finally:
            run("cleanup") if launched else None
    proof = copy / ".audit" / "proof"
    latest = proof / (proof / "LATEST").read_text().strip()
    legs = read_json(latest / "results.json", {"legs": {}})["legs"]
    write_json(folder / f"control-{number}.legs.json", legs)
    failed = {
        name: [c["name"] for c in entry["assertions"] if not c["ok"]]
        + ([entry["error"]] if "error" in entry else [])
        for name, entry in legs.items()
    }
    # Only the api legs run a second time, on the D1 stand-in.
    variants = [leg_name, f"{leg_name}@d1"] if leg_name.startswith("api-") else [leg_name]
    ok = bool(launched and driven == 1) and all(
        any(expected in check for check in failed.get(name, [])) for name in variants
    )
    return {"control": label, "leg": leg_name, "file": file, "expected_to_fail": expected,
            "ok": ok, "failed_checks": failed}


def guard_on_live_d1() -> dict:
    """The one guard no leg can reach without a real Cloudflare account."""
    ok = (bool(refusal("family", {})) and bool(refusal("family-verify", {"users": 1}))
          and refusal("family-verify", {"system_controls": 1, "users": 0}) is None)
    return {"control": "--live-d1 takes only an empty *-verify database", "ok": ok}


def main() -> None:
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                         capture_output=True, text=True).stdout.strip()
    folder = REPO / ".audit" / "proof" / f"negative-control-{sha}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    folder.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="namasteparent-controls-") as temp:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(
                lambda item: run_control(*item, folder, Path(temp)), enumerate(CONTROLS)))
    results.append(guard_on_live_d1())
    write_json(folder / "results.json", results)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True)
    lines = [f"# Negative controls at `{sha}`" + (" (UNCOMMITTED changes)" if dirty.stdout else ""), "",
             "Each rule was broken in a throwaway copy, and its leg had to fail on the check named.", "",
             "| Rule broken | Leg | Check that failed | Seen to fail |", "| --- | --- | --- | --- |"]
    lines += [f"| {r['control']} | {r.get('leg', 'self-check')} | {r.get('expected_to_fail', '')} | "
              f"{'yes' if r['ok'] else 'NO'} |" for r in results]
    (folder / "NEGATIVE-CONTROLS.md").write_text("\n".join(lines) + "\n")
    for result in results:
        print(f"  {'ok  ' if result['ok'] else 'FAIL'} {result['control']}")
    print(f"  {folder.relative_to(REPO)}: {sum(r['ok'] for r in results)}/{len(results)}")
    sys.exit(0 if all(r["ok"] for r in results) else 1)


if __name__ == "__main__":
    main()
