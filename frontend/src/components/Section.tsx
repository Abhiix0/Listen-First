import type { ReactNode } from "react";

/**
 * Editorial section wrapper with a kicker line, heading and body slot.
 * Keeps heading levels consistent across screens (h2 inside sections).
 */
export function Section({
  kicker,
  heading,
  children,
  id,
}: {
  kicker?: string;
  heading?: string;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section id={id} className="mb-12 last:mb-0">
      {kicker && <p className="kicker mb-3">{kicker}</p>}
      {heading && <h2 className="mb-5 text-forest-cream">{heading}</h2>}
      <div className="text-forest-sage/90">{children}</div>
    </section>
  );
}
