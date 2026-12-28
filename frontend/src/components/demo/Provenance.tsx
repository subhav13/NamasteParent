/**
 * Where an exhibit of the demo comes from, in words. Every exhibit that is not part of the recorded
 * calls says one of these, from its `by` field: "hand", or the model that a script of ours ran.
 */
export function Provenance({ by, on, tried = false, hand }: { by: string; on?: string; tried?: boolean; hand?: string }) {
  // Beside what a model really did, say which part is ours.
  const ours = hand ?? (tried ? "The difference shown is ours, written to show the screen." : "Written by us to show the screen. Not tried live yet.");
  return (
    <p className="text-xs font-medium text-slate-500">
      {by === "hand" ? ours : `Recorded from ${by}${on ? ` on ${on}` : ""}.`}
    </p>
  );
}
