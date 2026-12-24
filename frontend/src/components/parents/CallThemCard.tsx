import { PhoneCall } from "lucide-react";
import { callPrompt } from "@/lib/health";
import type { CallLog, Parent } from "@/lib/types";
import { styles } from "../ui/styles";

/** The point of the app: your own call, with something to say. */
export function CallThemCard({ parent, logs }: { parent: Parent; logs: CallLog[] }) {
  const { note, starters } = callPrompt(logs);
  return (
    <div className={`${styles.card} space-y-3`}>
      {note && <p className="text-sm font-semibold text-slate-800">{note}</p>}
      <a href={`tel:${parent.phone_number}`} className={`${styles.primary} w-full hover:bg-[#0a3266]`}>
        <PhoneCall size={16} aria-hidden="true" /> Call {parent.name} yourself
      </a>
      {starters.length > 0 && (
        <div>
          <h3 className="text-sm font-extrabold text-brand-navy">Something to ask</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-700">
            {starters.map((starter) => (
              <li key={starter} className="break-words">{starter}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
