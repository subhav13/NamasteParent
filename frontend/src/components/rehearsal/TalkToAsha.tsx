"use client";

/**
 * "Talk to Asha yourself": you play the invented parent, in the browser, for a short while.
 * Shown only when the server says it is switched on. The button says the price.
 */

import { PhoneOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { check, inBrowser, mayOffer, offer, type Offer } from "@/lib/rehearsal/browser";
import { changed } from "@/lib/rehearsal/list";
import { talk, type Line, type Over, type Phase } from "@/lib/rehearsal/talk";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { Transcript } from "./Cases";
import { TalkOffer } from "./TalkOffer";

const PHASES: Record<Phase, string> = {
  checking: "One moment…",
  asking: "Allow the microphone to begin…",
  connecting: "Connecting…",
  listening: "Asha is listening",
  speaking: "Asha is speaking",
  goodbye: "Asha is saying goodbye",
};

const ENDINGS = { you: "You ended the talk.", asha: "Asha ended the call.", time: "The time was up.", lost: "The connection was lost.", failed: "" };

const clock = (ms: number) => {
  const left = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
};

/** What our check made of the talk, or why it could not be asked. */
type Checked = { lines: (Line & { now: string | null })[] } | "failed" | null;

function Summary({ checked }: { checked: Checked }) {
  if (checked === "failed") return <p className="text-sm font-semibold text-red-700">Our check could not be run on this talk.</p>;
  if (!checked) return <p className="text-sm text-slate-600">Running our check over what was said…</p>;
  const said = checked.lines.filter((line) => line.who === "asha").length;
  const differ = changed(checked.lines).length;
  return (
    <p className="font-bold text-slate-900">
      {differ === 0
        ? "Our check, which looks only at medicines, would have changed nothing Asha said."
        : `Our check would have replaced ${differ} of the ${said} things Asha said.`}
    </p>
  );
}

export function TalkToAsha() {
  const [offered, setOffered] = useState<Offer | null>(null);
  const [choice, setChoice] = useState(0);
  const [phase, setPhase] = useState<Phase | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [endsAt, setEndsAt] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const [over, setOver] = useState<Over | null>(null);
  const [checked, setChecked] = useState<Checked>(null);
  const running = useRef<{ end(): void } | null>(null);
  const attempt = useRef(0); // an earlier talk's answers are not shown under a later one

  useEffect(() => {
    if (!mayOffer()) return;
    offer().then(setOffered, () => {}); // nothing to show, then
  }, []);

  // Leaving the page hangs up: a talk is paid by the minute.
  useEffect(() => {
    const end = () => running.current?.end();
    window.addEventListener("pagehide", end);
    return () => {
      window.removeEventListener("pagehide", end);
      end();
    };
  }, []);

  useEffect(() => {
    if (endsAt === null || over) return;
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [endsAt, over]);

  if (!offered?.available) return null;
  const talking = phase !== null && over === null;

  function start() {
    if (!offered?.available || talking) return;
    const mine = ++attempt.current;
    const said: Line[] = [];
    const language = offered.languages[choice];
    setPhase("checking");
    setLines([]);
    setEndsAt(null);
    setOver(null);
    setChecked(null);
    running.current = talk(inBrowser(language), offered.seconds, {
      onPhase: setPhase,
      onTime: (at) => {
        setEndsAt(at);
        setNow(Date.now());
      },
      onLine: (line) => {
        said.push(line);
        setLines([...said]);
      },
      onOver: (ending) => {
        setOver(ending);
        offer().then(setOffered, () => {}); // the day's talks may now be used up
        if (!said.some((line) => line.who === "asha")) return;
        check(said, language.name).then(
          (answer) => {
            if (attempt.current === mine) setChecked({ lines: said.map((line, at) => ({ ...line, now: answer.lines[at]?.now ?? null })) });
          },
          () => {
            if (attempt.current === mine) setChecked("failed");
          },
        );
      },
    });
  }

  return (
    <section aria-labelledby="talk-to-asha" className={`${styles.card} space-y-3`}>
      <h2 id="talk-to-asha" className="text-lg font-extrabold text-brand-navy">
        Talk to Asha yourself
      </h2>
      <p className="text-sm text-slate-700">
        You play Kamala, 68, an invented parent. Asha rings for her son Ravi, to ask about her day. She has no medicine list.
      </p>

      {!talking && (
        <TalkOffer offered={offered} choice={choice} onChoice={setChoice} onStart={start} again={over !== null} />
      )}

      {talking && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-brand-navy p-3 text-white">
          <p role="status" className="flex items-center gap-2 font-bold">
            <span aria-hidden="true" className={`size-3 rounded-full ${phase === "speaking" ? "animate-pulse bg-amber-300" : "bg-emerald-300"}`} />
            {PHASES[phase]}
          </p>
          {endsAt !== null && (
            <p className="font-mono text-sm" aria-label="Time left">
              {clock(endsAt - now)}
            </p>
          )}
          <button type="button" className={styles.danger} onClick={() => running.current?.end()}>
            <PhoneOff size={18} aria-hidden="true" /> End the talk
          </button>
        </div>
      )}

      {/* Why there is no talk is already said where the button would be. */}
      {over && over.why === "failed" && over.problem !== offered.closed && <ErrorNote message={over.problem ?? ""} />}
      {over && over.why !== "failed" && (
        <p role="status" className="text-sm font-semibold text-slate-700">
          {ENDINGS[over.why]}
        </p>
      )}
      {over && lines.some((line) => line.who === "asha") && <Summary checked={checked} />}
      {lines.length > 0 && (
        <div aria-live="polite">
          <Transcript lines={checked && checked !== "failed" ? checked.lines : lines} parent="You" />
        </div>
      )}
    </section>
  );
}
