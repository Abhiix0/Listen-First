/**
 * Colour-coded pill indicating the learner's current communication category.
 * Shown only on the trainer overlay; never during the conversation itself.
 */
const COLOURS: Record<string, string> = {
  RESPECTFUL: "bg-emerald-800/60 text-emerald-200 border-emerald-600/40",
  PATIENT:    "bg-teal-800/60 text-teal-200 border-teal-600/40",
  NEUTRAL:    "bg-forest-mid/40 text-forest-sage border-forest-mid/30",
  RUSHED:     "bg-amber-800/60 text-amber-200 border-amber-600/40",
  FORCEFUL:   "bg-orange-800/60 text-orange-200 border-orange-600/40",
  DISMISSIVE: "bg-rose-900/60 text-rose-200 border-rose-700/40",
};

export function BehaviourBadge({ category }: { category: string | null | undefined }) {
  if (!category) return null;
  const cls = COLOURS[category.toUpperCase()] ?? COLOURS["NEUTRAL"];
  return (
    <span
      className={`inline-flex items-center rounded-full border px-3 py-0.5 font-body text-xs font-semibold uppercase tracking-widest ${cls}`}
    >
      {category}
    </span>
  );
}
