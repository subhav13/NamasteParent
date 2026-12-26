const button =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-50";

export const styles = {
  primary: `${button} bg-brand-navy text-white enabled:hover:bg-[#0a3266]`,
  secondary: `${button} border border-slate-300 bg-white text-brand-navy enabled:hover:bg-slate-50`,
  /** Small enough for two to share a row on a phone, and still a finger's height. */
  beside: `${button} !px-3 !text-xs border border-slate-300 bg-white text-brand-navy enabled:hover:bg-slate-50`,
  danger: `${button} bg-red-700 text-white enabled:hover:bg-red-800`,
  quiet: `${button} text-slate-600 enabled:hover:bg-slate-100`,
  input:
    "min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 aria-invalid:border-red-600 disabled:bg-slate-100 disabled:text-slate-500",
  card: "rounded-3xl border border-slate-200 bg-white p-5 shadow-sm",
};
