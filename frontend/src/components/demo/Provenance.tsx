/**
 * Where an exhibit of the demo comes from, in words. Every exhibit that is not part of the recorded
 * calls says one of these, from its `by` field: "hand", or the model that a script of ours ran.
 */
export function Provenance({ by, on }: { by: string; on?: string }) {
  return (
    <p className="text-xs font-medium text-slate-500">
      {by === "hand" ? "Written by us to show the screen. Not tried live yet." : `Recorded from ${by}${on ? ` on ${on}` : ""}.`}
    </p>
  );
}
