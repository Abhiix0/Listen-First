/**
 * Brand lock-up: wordmark plus standing tagline.
 *
 * Rendered as a paragraph, not a heading, so screen-reader heading order
 * stays owned by each screen's own h1.
 */
export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <p className={compact ? "leading-tight" : "leading-tight mb-10"}>
      <span className="block font-display text-2xl tracking-[0.08em] text-forest-cream">
        MARGARET<span className="text-forest-sand">.</span>
      </span>
      {!compact && (
        <span className="mt-1 block text-sm tracking-wide text-forest-sage/85">
          Every person deserves to be heard.
        </span>
      )}
    </p>
  );
}
