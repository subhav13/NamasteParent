import { moodEmoji } from "@/lib/health";
import type { CallLog } from "@/lib/types";

const list = (items: string[] | undefined) => items?.join(", ");

export function CheckInFacts({ log }: { log: CallLog }) {
  const responded = (log.medicine_answers ?? []).filter(({ answer }) => answer === "not verified").map(({ name }) => name);
  const unanswered = (log.medicine_answers ?? []).filter(({ answer }) => answer === "no answer").map(({ name }) => name);
  const medicines = [
    log.medicine_status === "taken" || log.medicine_status === "partial"
      ? `previously reported as ${log.medicine_status} (unverified)`
      : log.medicine_status && log.medicine_status !== "unknown" ? log.medicine_status : "",
    log.medicines_taken?.length ? `previously reported taking ${list(log.medicines_taken)} (unverified)` : "",
    log.medicines_pending?.length ? `pending ${list(log.medicines_pending)}` : "",
    responded.length ? "asked, not verified: " + list([...new Set(responded)]) : "",
    unanswered.length ? `no answer about ${list([...new Set(unanswered)])}` : "",
  ].filter(Boolean);
  const facts: [string, string | undefined][] = [
    ["Mood", log.mood ? `${moodEmoji(log.mood)} ${log.mood}` : undefined],
    ["Sleep", log.sleep ?? undefined],
    ["Breakfast", list(log.breakfast_items)],
    ["Lunch", list(log.lunch_items)],
    ["Dinner", list(log.dinner_items)],
    ["Snacks", list(log.snacks_items)],
    ["Skipped meals", list(log.skipped_meals)],
    ["Medicines", medicines.join("; ")],
  ];
  const known = facts.filter(([, value]) => value && value.toLowerCase() !== "unknown");

  if (known.length === 0) return null;
  return (
    <>
      <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
        {known.map(([label, value]) => (
          <div key={label} className="rounded-xl bg-slate-50 p-2">
            <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</dt>
            <dd className="break-words font-medium text-slate-800">{value}</dd>
          </div>
        ))}
      </dl>
      {log.marked_by_hand && (
        <p className="text-xs font-medium text-slate-500">Marked by hand for the demo. {log.marked_by_hand}</p>
      )}
    </>
  );
}
