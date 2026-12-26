import { styles } from "../ui/styles";

/** The visitor confirmed something other than what the recorded call asked about. */
export function Unfit({ busy, onUseRecorded }: { busy: boolean; onUseRecorded: () => void }) {
  return (
    <section aria-label="Not what was recorded" className="space-y-2 rounded-2xl border border-amber-300 bg-amber-50 p-3">
      <p className="text-sm font-semibold text-slate-900">
        <strong>You confirmed something else.</strong> The recorded call asked about both medicines.
      </p>
      <button type="button" className={styles.primary} disabled={busy} onClick={onUseRecorded}>
        Use both, as recorded
      </button>
    </section>
  );
}
