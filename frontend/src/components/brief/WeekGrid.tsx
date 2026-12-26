"use client";

import { useMemo } from "react";
import { askedAbout, medicineSummary, weekOf, type CellState } from "@/lib/brief";
import { careDay } from "@/lib/doses";
import { DEFAULT_TIME_ZONE } from "@/lib/schedule";
import type { CallLog, Parent } from "@/lib/types";
import { styles } from "../ui/styles";

// Each state has its own words as well as its own colour. A gap is dashed, never green.
const TONES: Record<CellState, string> = {
  good: "border-emerald-200 bg-emerald-50 text-emerald-900",
  watch: "border-amber-300 bg-amber-50 text-amber-900",
  bad: "border-red-300 bg-red-100 font-extrabold text-red-900",
  plain: "border-slate-300 bg-slate-50 text-slate-800",
  gap: "border-dashed border-slate-300 bg-white text-slate-500",
};

const ROWS = [
  { key: "mood", label: "Mood" },
  { key: "meals", label: "Meals" },
  { key: "medicines", label: "Medicines" },
  { key: "sleep", label: "Sleep" },
] as const;

const shortDay = new Intl.DateTimeFormat("en-IN", { weekday: "short", timeZone: "UTC" });

export function WeekGrid({ parent, logs, now }: { parent: Parent; logs: CallLog[]; now: number }) {
  const zone = parent.timezone || DEFAULT_TIME_ZONE;
  const week = useMemo(() => weekOf({ logs, timeZone: zone, now }), [logs, zone, now]);
  const today = careDay(new Date(now), zone);
  const medicines =
    parent.takes_medications || parent.medicines_confirmed || week.some(({ medicines: cell }) => askedAbout(cell));
  const rows = ROWS.filter(({ key }) => key !== "medicines" || medicines);

  return (
    <section aria-labelledby="week" className={`${styles.card} space-y-3`}>
      <h3 id="week" className="font-extrabold text-brand-navy">
        Seven days at a glance
      </h3>
      {medicines && <p className="text-sm font-semibold text-slate-700">{medicineSummary(week)}</p>}
      {/* A day to a row: seven columns would not fit a phone, and today must never be off screen. */}
      <table className="w-full table-fixed border-separate border-spacing-1 text-center text-xs">
        <thead>
          <tr>
            <th scope="col" className="w-12 text-left font-bold text-slate-600">
              Day
            </th>
            {rows.map(({ key, label }) => (
              <th key={key} scope="col" className="font-bold text-slate-600">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {week.toReversed().map((view) => (
            <tr key={view.day}>
              <th scope="row" className="text-left font-bold text-slate-700">
                {view.day === today ? "Today" : shortDay.format(new Date(view.day))}
              </th>
              {rows.map(({ key }) => (
                <td key={key} className={`break-words rounded-lg border px-px py-2 ${TONES[view[key].state]}`}>
                  {view[key].text}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
