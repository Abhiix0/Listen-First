import { useState } from "react";
import { CameraOff } from "lucide-react";
import { PORTRAIT_ALT, PORTRAIT_SRC } from "../assets/portrait";

/**
 * Margaret's portrait treatment.
 *
 * - One asset, one crop discipline (see .portrait-frame in index.css).
 * - Decorative variants collapse the alt text so screen readers are not
 *   re-read the same description twice per screen.
 * - If the asset fails to load, a labelled fallback block appears in place;
 *   nothing about the page becomes unusable.
 */
export function Portrait({
  decorative = false,
  className = "",
}: {
  decorative?: boolean;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);

  return (
    <figure className={`portrait-frame ${className}`}>
      {failed ? (
        <div
          className="portrait-placeholder flex flex-col items-center justify-center gap-3 p-8 text-center"
          role="img"
          aria-label="Margaret's portrait could not be loaded."
        >
          <CameraOff aria-hidden="true" className="h-8 w-8 text-forest-sand" />
          <p className="font-body text-sm text-forest-sage/90">
            Margaret's portrait is unavailable right now. The training itself
            does not depend on it.
          </p>
        </div>
      ) : (
        <img
          src={PORTRAIT_SRC}
          alt={decorative ? "" : PORTRAIT_ALT}
          loading="eager"
          decoding="async"
          onError={() => setFailed(true)}
        />
      )}
      <div className="portrait-scrim" aria-hidden="true" />
    </figure>
  );
}
