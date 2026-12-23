import { useState } from "react";
import { ArrowLeft, MessageSquareText, Mic, ShieldQuestion } from "lucide-react";
import { Brand } from "../components/Brand";
import { Button } from "../components/Button";
import { Portrait } from "../components/Portrait";
import { ResponsiveContainer } from "../components/ResponsiveContainer";
import { Section } from "../components/Section";
import { StatusNotice } from "../components/StatusNotice";

/**
 * Screen 2 — scenario briefing and consent-centred objectives.
 *
 * "Begin Conversation" delegates to the app-provided boundary callback. When
 * the boundary reports failure, the screen says so; it never fabricates a
 * session or a Margaret reply.
 */
export function BriefingScreen({
  onBack,
  onBegin,
}: {
  onBack: () => void;
  onBegin: () => Promise<boolean>;
}) {
  const [beginFailed, setBeginFailed] = useState(false);

  async function handleBegin() {
    const started = await onBegin();
    setBeginFailed(!started);
  }

  return (
    <div className="relative flex flex-1">
      <ResponsiveContainer
        wide
        className="grid gap-12 py-28 lg:grid-cols-[minmax(0,7fr)_minmax(0,4fr)] lg:gap-16"
      >
        <main id="main-content" tabIndex={-1} className="rise-in">
          <Brand compact />
          <p className="kicker mb-4">Before you begin</p>
          <h1 className="mb-8 text-forest-cream">Briefing</h1>

          <Section heading="Who you are meeting">
            <p className="max-w-[60ch]">
              Margaret Elspeth Fairfax is 82, a former primary school teacher,
              widowed, and living at Riverside View Care Home. She has mild
              memory difficulties: recent events blur, while her long
              memories stay vivid. She believes she washed yesterday. She is
              proud, private, and firm — never distressed.
            </p>
          </Section>

          <Section heading="The situation">
            <p className="max-w-[60ch]">
              It is mid-morning. A care assistant — you — has stopped by her
              room to offer help with freshening up, which for Margaret today
              means a shower she does not want. How you conduct the next few
              exchanges is the whole exercise.
            </p>
          </Section>

          <Section kicker="Learning objectives" heading="What good looks like">
            <ul className="max-w-[62ch] list-disc space-y-2 pl-6 marker:text-forest-sand">
              <li>Ask permission before acting, every time.</li>
              <li>Communicate calmly, at Margaret's pace, without pressure.</li>
              <li>Acknowledge her preferences and feelings out loud.</li>
              <li>Respect refusal — an accepted “no” is a successful outcome.</li>
            </ul>
          </Section>

          <Section heading="How the practice works">
            <ul className="max-w-[62ch] space-y-4">
              <li className="flex items-start gap-3">
                <Mic aria-hidden="true" className="mt-1 h-5 w-5 shrink-0 text-forest-sand" />
                <span>
                  Speak or type — whichever you are comfortable with. Voice is
                  optional; the keyboard path is complete on its own.
                </span>
              </li>
              <li className="flex items-start gap-3">
                <MessageSquareText aria-hidden="true" className="mt-1 h-5 w-5 shrink-0 text-forest-sand" />
                <span>
                  Margaret is a simulated character, not a person. Nothing you
                  say reaches a real resident.
                </span>
              </li>
              <li className="flex items-start gap-3">
                <ShieldQuestion aria-hidden="true" className="mt-1 h-5 w-5 shrink-0 text-forest-sand" />
                <span>
                  Trainer support is available during the conversation, and
                  you may pause the session at any moment.
                </span>
              </li>
            </ul>
          </Section>

          <div className="mb-6">
            <StatusNotice tone="positive">
              Margaret may refuse throughout. Refusal is an acceptable
              outcome — you are scored on communication, consent and dignity,
              never on her compliance.
            </StatusNotice>
          </div>

          {beginFailed && (
            <div className="mb-6" role="status">
              <StatusNotice>
                The conversation could not be started — the session server
                could not be reached, so nothing was created on your behalf.
                You can try again in a moment.
              </StatusNotice>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-4">
            <Button variant="secondary" onClick={onBack}>
              <ArrowLeft aria-hidden="true" className="h-4 w-4" />
              Back
            </Button>
            <Button onClick={handleBegin}>Begin Conversation</Button>
          </div>
        </main>

        <aside aria-label="Margaret at a glance" className="lg:pt-24">
          <Portrait className="aspect-[4/5] w-full" decorative />
          <p className="mt-4 max-w-[38ch] text-sm text-forest-sage/75">
            Margaret, 82 — fictional resident of Riverside View Care Home.
            Portrait shown is a placeholder pending licensed artwork.
          </p>
        </aside>
      </ResponsiveContainer>
    </div>
  );
}
