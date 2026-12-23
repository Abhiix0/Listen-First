import { useEffect, useRef, useState } from "react";
import { HandHeart, RotateCcw, Send, Square } from "lucide-react";
import { Button } from "../components/Button";
import { ResponsiveContainer } from "../components/ResponsiveContainer";
import { StatusNotice } from "../components/StatusNotice";
import { useSessionLifecycle } from "../hooks/useSessionLifecycle";

/**
 * Screen 3 (functional shell) — server-managed conversation lifecycle.
 *
 * Phase 03 scope: start, resume, send text, request support, end, terminal
 * status. Cinematic styling and voice input arrive in later phases. Every
 * message shown comes from the backend; the client generates none.
 */
export function SessionScreen({
  sessionId,
  onSessionStarted,
}: {
  sessionId: string | null;
  onSessionStarted: (sessionId: string) => void;
}) {
  const lifecycle = useSessionLifecycle({ sessionId });
  const { state } = lifecycle;
  const startedRef = useRef(false);
  const [draft, setDraft] = useState("");

  // Resume authoritative state when arriving with a session id.
  useEffect(() => {
    if (sessionId && !startedRef.current) {
      startedRef.current = true;
      void lifecycle.resume();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  // Propagate newly created session ids to the app shell exactly once.
  useEffect(() => {
    if (state.sessionId && state.phase !== "idle" && state.phase !== "error") {
      onSessionStarted(state.sessionId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.sessionId]);

  const canCompose =
    state.phase === "active" && !state.sending && draft.trim().length > 0;

  const phaseLabel: Record<string, string> = {
    idle: "Ready to begin",
    loading: "Loading session…",
    active: "Conversation active",
    escalated: "Session paused — support requested",
    completed: "Session ended",
    expired: "Session expired",
    error: "Session unavailable",
  };

  return (
    <div className="flex flex-1 items-start justify-center px-4 py-28">
      <ResponsiveContainer className="w-full max-w-2xl">
        <main id="main-content" tabIndex={-1} className="outline-none">
          <p className="kicker mb-3">Conversation</p>
          <h1 className="mb-6 text-forest-cream">Speaking with Margaret</h1>

          <p
            role="status"
            aria-live="polite"
            className="mb-6 inline-flex rounded-full border border-forest-mid/50 px-4 py-1.5 font-body text-sm text-forest-sage"
          >
            {phaseLabel[state.phase] ?? "Conversation"}
          </p>

          {/* ── Start / recovery states ─────────────────────────────── */}
          {(state.phase === "idle" || state.phase === "loading") && (
            <div className="surface-card p-8">
              <h2 className="mb-4 text-forest-cream">Begin the conversation</h2>
              <p className="mb-6 max-w-[52ch] text-forest-sage/90">
                The session is created by the server when you begin. Your
                messages are sent one at a time and always delivered through
                the server — Margaret’s replies come from the same channel.
              </p>
              <Button
                onClick={() => void lifecycle.begin()}
                unavailableReason={
                  state.phase === "loading"
                    ? "The session is being created."
                    : undefined
                }
              >
                Begin Conversation
              </Button>
            </div>
          )}

          {state.phase === "expired" && (
            <div className="surface-card p-8">
              <h2 className="mb-4 text-forest-cream">This session is gone</h2>
              <p className="mb-6 max-w-[52ch] text-forest-sage/90">
                The server no longer holds it — the prototype keeps sessions
                in memory, so restarting the backend or a long pause clears
                them. Starting again creates a fresh conversation; nothing was
                stored on your device beyond an opaque session id.
              </p>
              <Button onClick={() => void lifecycle.begin()}>
                Start a new conversation
              </Button>
            </div>
          )}

          {state.phase === "error" && (
            <div className="surface-card p-8">
              <h2 className="mb-4 text-forest-cream">Session unavailable</h2>
              <Button onClick={() => void lifecycle.begin()}>
                Try to begin again
              </Button>
            </div>
          )}

          {/* ── Transcript ───────────────────────────────────────────── */}
          {(state.phase === "active" ||
            state.phase === "escalated" ||
            state.phase === "completed") && (
            <div className="surface-card mb-6 p-6">
              <ol
                aria-label="Conversation transcript"
                aria-busy={state.sending}
                className="mb-0 max-h-[52vh] list-none space-y-4 overflow-y-auto p-0"
              >
                {state.transcript.map((message) => (
                  <li
                    key={message.message_id}
                    className={
                      message.role === "learner"
                        ? "rounded-2xl bg-forest-sand/15 px-4 py-3 text-right text-forest-cream"
                        : "rounded-2xl bg-forest-deepest/45 px-4 py-3 text-forest-sage"
                    }
                  >
                    <span className="mb-1 block font-body text-xs uppercase tracking-widest text-forest-sand/80">
                      {message.role === "learner" ? "You" : "Margaret"}
                    </span>
                    {message.text}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {/* ── Error notice ─────────────────────────────────────────── */}
          {state.lastError && (
            <div className="mb-6" role="alert">
              <StatusNotice>
                {state.lastError}
                <button
                  type="button"
                  onClick={lifecycle.dismissError}
                  className="ml-3 underline underline-offset-4"
                >
                  Dismiss
                </button>
              </StatusNotice>
            </div>
          )}

          {/* ── Composer ─────────────────────────────────────────────── */}
          {state.phase === "active" && (
            <form
              className="mb-6"
              onSubmit={(event) => {
                event.preventDefault();
                if (!canCompose) return;
                const text = draft;
                setDraft("");
                void lifecycle.send(text);
              }}
            >
              <label
                htmlFor="turn-input"
                className="mb-2 block font-body text-sm text-forest-sage"
              >
                Your message to Margaret
              </label>
              <textarea
                id="turn-input"
                value={draft}
                maxLength={2000}
                rows={3}
                disabled={state.sending}
                aria-describedby="turn-input-hint"
                onChange={(event) => setDraft(event.target.value)}
                className="mb-3 w-full rounded-xl border border-forest-mid/50 bg-forest-deepest/70 px-4 py-3 font-body text-forest-cream placeholder:text-forest-sage/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-forest-sand disabled:opacity-60"
                placeholder="Speak to Margaret as you would in her room."
              />
              <p id="turn-input-hint" className="mb-4 text-xs text-forest-sage/70">
                One message at a time. If delivery fails, retrying reuses the
                same message — it will not be sent twice.
              </p>
              <div className="flex flex-wrap items-center gap-4">
                <Button type="submit" unavailableReason={
                  state.sending
                    ? "Your message is being delivered."
                    : !draft.trim()
                      ? "Write a message first."
                      : undefined
                }>
                  {state.sending ? "Sending…" : "Send"}
                  <Send aria-hidden="true" className="h-4 w-4" />
                </Button>
                {state.pendingRetry && (
                  <Button
                    variant="secondary"
                    onClick={() => void lifecycle.send(state.pendingRetry!.text)}
                  >
                    <RotateCcw aria-hidden="true" className="h-4 w-4" />
                    Retry last message
                  </Button>
                )}
                <Button
                  variant="secondary"
                  onClick={() => void lifecycle.requestSupport()}
                >
                  <HandHeart aria-hidden="true" className="h-4 w-4" />
                  Request support
                </Button>
                <Button variant="secondary" onClick={() => void lifecycle.end()}>
                  <Square aria-hidden="true" className="h-4 w-4" />
                  End session
                </Button>
              </div>
            </form>
          )}

          {/* ── Support pause panel ──────────────────────────────────── */}
          {state.phase === "escalated" && (
            <div className="surface-card mb-6 p-6">
              <h2 className="mb-3 text-forest-cream">Session paused</h2>
              <p className="mb-4 max-w-[52ch] text-forest-sage/90">
                Support has been requested. Roleplay has stopped and no further
                messages can be sent. You can still end the session when you
                are ready.
              </p>
              <Button onClick={() => void lifecycle.end()}>End session</Button>
            </div>
          )}

          {/* ── Terminal panel with honest feedback placeholder ──────── */}
          {state.phase === "completed" && (
            <div className="surface-card p-6">
              <h2 className="mb-3 text-forest-cream">Session ended</h2>
              <p className="mb-4 max-w-[52ch] text-forest-sage/90">
                {state.turnCount} learner turn
                {state.turnCount === 1 ? "" : "s"} recorded.
                {state.evaluationPending
                  ? " The server will generate your evaluation after the session ends."
                  : " An evaluation is not available for this session."}
              </p>
              <StatusNotice>
                Feedback and scores arrive in the next phase. Nothing is shown
                here because none has been produced for this session.
              </StatusNotice>
              {state.evaluationError && (
                <p className="mt-4 font-body text-sm text-forest-sage/85">
                  Evaluation could not be generated: {state.evaluationError}
                </p>
              )}
            </div>
          )}
        </main>
      </ResponsiveContainer>
    </div>
  );
}
