import { ArrowRight } from "lucide-react";
import { Brand } from "../components/Brand";
import { Button } from "../components/Button";
import { Portrait } from "../components/Portrait";
import { ResponsiveContainer } from "../components/ResponsiveContainer";

/**
 * Screen 1 — cinematic introduction.
 *
 * Composition: full-height forest field, portrait-led editorial column,
 * a headline that names the stance of the training, one CTA.
 */
export function WelcomeScreen({
  onMeetMargaret,
}: {
  onMeetMargaret: () => void;
}) {
  return (
    <div className="relative flex flex-1 items-center overflow-hidden">
      {/* Ambient wash; decorative only. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_80%_at_18%_8%,#17443a_0%,#092b28_58%)]"
      />

      <ResponsiveContainer
        wide
        className="relative grid items-center gap-10 py-28 sm:py-28 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-16"
      >
        <div className="rise-in order-2 lg:order-1">
          <main id="main-content" tabIndex={-1} className="outline-none">
            <Brand />
            <p className="kicker mb-4">Care training simulation</p>
            <h1 className="mb-6 max-w-[24ch] text-forest-cream">
              Practice the conversation before it matters.
            </h1>
            <p className="mb-8 max-w-[52ch] text-forest-sage/90">
              Step into a quiet morning at Riverside View. Margaret, 82, would
              rather not shower today. Your job is not to change her mind — it
              is to listen, ask, and leave her dignity intact. She may refuse
              you entirely. That is allowed.
            </p>
            <Button onClick={onMeetMargaret}>
              Meet Margaret
              <ArrowRight aria-hidden="true" className="h-4 w-4" />
            </Button>
          </main>
        </div>

        <div className="order-1 lg:order-2">
          <Portrait className="aspect-[4/5] w-full" />
        </div>
      </ResponsiveContainer>
    </div>
  );
}
