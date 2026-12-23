import type { ReactNode } from "react";
import { Info } from "lucide-react";

/**
 * Small, purposeful notice used only where the learner genuinely needs
 * context (simulated experience, feature availability, asset fallback).
 */
export function StatusNotice({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "positive";
}) {
  const border =
    tone === "positive"
      ? "border-forest-mid/70"
      : "border-forest-sand/55 bg-forest-sand/10";
  return (
    <p
      className={`flex items-start gap-3 rounded-xl border px-4 py-3 font-body text-sm text-forest-sage/95 ${border}`}
    >
      <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-forest-sand" />
      <span>{children}</span>
    </p>
  );
}
