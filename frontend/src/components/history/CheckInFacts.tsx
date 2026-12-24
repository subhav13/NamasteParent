import { moodEmoji } from "@/lib/health";
import type { CallLog } from "@/lib/types";

const list = (items: string[] | undefined) => items?.join(", ");

export function CheckInFacts({ log }: { log: CallLog }) {
  const medicines = [
    log.medicine_status && log.medicine_status !== "unknown" ? log.medicine_status : "",
    log.medicines_taken?.length ? `took ${list(log.medicines_taken)}` : "",
    log.medicines_pending?.length ? `pending ${list(log.medicines_pending)}` : "",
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

  return (
    <>
      {log.concerns && log.concerns.length > 0 && (
        <p className="break-words rounded-xl border border-orange-200 bg-orange-50 p-3 text-sm font-semibold text-orange-900">
          Please check: {list(log.concerns)}
        </p>
      )}
      {known.length > 0 && (
        <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
          {known.map(([label, value]) => (
            <div key={label} className="rounded-xl bg-slate-50 p-2">
              <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</dt>
              <dd className="break-words font-medium text-slate-800">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}
