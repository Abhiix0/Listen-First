import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  HandHeart,
  Mic,
  MicOff,
  RotateCcw,
  Send,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { Button } from "../components/Button";
import { Portrait } from "../components/Portrait";
import { ResponsiveContainer } from "../components/ResponsiveContainer";
import { StatusNotice } from "../components/StatusNotice";
import { useSpeech } from "../hooks/useSpeech";
import { useSessionLifecycle } from "../hooks/useSessionLifecycle";
import type { TranscriptMessageDto } from "../types/api";

/** ─── prop types ─────────────────────────────────────────────── */
export interface SimulationScreenProps {
  sessionId: string | null;
  onSessionStarted: (sessionId: string) => void;
}

/** ─── Status label map ──────────────────────────────────────── */
const PHASE_LABEL: Record<string, string> = {
  idle:      "Ready to begin",
  loading:   "Starting session…",
  active:    "Conversation active",
  escalated: "Session paused",
  completed: "Session ended",
  expired:   "Session expired",
  error:     "Session unavailable",
};

const SPEECH_STATUS_LABEL: Record<string, string> = {
  requesting:        "Requesting microphone…",
  listening:         "Listening…",
  processing:        "Heard you — reviewing…",
  error_permission:  "Microphone permission denied",
  error_no_speech:   "No speech detected",
  error_unavailable: "Microphone unavailable",
  error_other:       "Speech recognition error",
};

/** ─── TranscriptMessage component ───────────────────────────── */
function Message({
  message,
  isLatestMargaret,
  onReplay,
  synthStatus,
}: {
  message: TranscriptMessageDto;
  isLatestMargaret: boolean;
  onReplay: () => void;
  synthStatus: string;
}) {
  const isLearner = message.role === "learner";
  return (
    <li
      className={`flex flex-col gap-1 ${isLearner ? "items-end" : "items-start"}`}
    >
      <span className="font-body text-xs uppercase tracking-widest text-forest-sand/70">
        {isLearner ? "You" : "Margaret"}
      </span>
      <div
        className={`max-w-[88%] rounded-2xl px-4 py-3 font-body text-sm leading-relaxed ${
          isLearner
            ? "bg-forest-sand/15 text-forest-cream"
            : "bg-forest-deepest/60 text-forest-sage"
        }`}
      >
        {message.text}
        {!isLearner && isLatestMargaret && (
          <button
            type="button"
            onClick={onReplay}
            aria-label={
              synthStatus === "speaking"
                ? "Currently speaking — click to replay"
                : "Replay Margaret's last reply"
            }
            className="ml-2 inline-flex items-center gap-1 rounded-full border border-forest-mid/40 px-2 py-0.5 text-xs text-forest-sage/70 hover:text-forest-cream"
          >
            {synthStatus === "speaking" ? (
              <Volume2 aria-hidden className="h-3.5 w-3.5" />
            ) : (
              <RotateCcw aria-hidden className="h-3 w-3" />
            )}
          </button>
        )}
      </div>
    </li>
  );
}

/** ─── Main screen ───────────────────────────────────────────── */
export function SimulationScreen({
  sessionId,
  onSessionStarted,
}: SimulationScreenProps) {
  const lifecycle = useSessionLifecycle({ sessionId });
  const { state } = lifecycle;

  const [draft, setDraft] = useState("");
  const startedRef = useRef(false);
  const transcriptEndRef = useRef<HTMLLIElement>(null);

  // Voice — final recognised text fills the composer for review before send.
  const handleFinalTranscript = useCallback((text: string) => {
    setDraft((prev) => (prev ? `${prev} ${text}` : text));
  }, []);

  const speech = useSpeech(handleFinalTranscript);

  // ── Auto-speak latest Margaret reply ────────────────────────────
  const lastSpokenTurnRef = useRef("");
  useEffect(() => {
    if (state.phase !== "active") return;
    const msgs = state.transcript;
    const latest = msgs[msgs.length - 1];
    if (!latest || latest.role !== "margaret") return;
    if (latest.message_id === lastSpokenTurnRef.current) return;
    lastSpokenTurnRef.current = latest.message_id;
    speech.speak(latest.text, latest.message_id);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.transcript, state.phase]);

  // ── Cancel voice on terminal transition ─────────────────────────
  useEffect(() => {
    if (state.phase === "escalated" || state.phase === "completed") {
      speech.cancelAll();
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.phase]);

  // ── Resume on arriving with an existing session id ───────────────
  useEffect(() => {
    if (sessionId && !startedRef.current) {
      startedRef.current = true;
      void lifecycle.resume();
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  // ── Propagate new session id once ───────────────────────────────
  useEffect(() => {
    if (state.sessionId && state.phase !== "idle" && state.phase !== "error") {
      onSessionStarted(state.sessionId);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.sessionId]);

  // ── Auto-scroll transcript ───────────────────────────────────────
  useEffect(() => {
    try {
      transcriptEndRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
    } catch {
      // scrollIntoView not available in test environments.
    }
  }, [state.transcript]);

  // ── Send handler (shared text + voice path) ──────────────────────
  function handleSend() {
    const text = draft.trim();
    if (!text || state.phase !== "active" || state.sending) return;
    setDraft("");
    speech.stopListening();
    speech.stopSpeaking();
    void lifecycle.send(text);
  }

  // ── Support handler: cancel voice immediately ────────────────────
  function handleRequestSupport() {
    speech.cancelAll();
    void lifecycle.requestSupport();
  }

  // ── Mic toggle ───────────────────────────────────────────────────
  function handleMicToggle() {
    if (speech.status === "listening") {
      speech.stopListening();
    } else {
      speech.startListening();
    }
  }

  const isListening = speech.status === "listening";
  const isSpeaking = speech.synthStatus === "speaking";
  const hasTranscript = state.transcript.length > 0;

  const latestMargaretId = [...state.transcript]
    .reverse()
    .find((m: { role: string; message_id: string }) => m.role === "margaret")
    ?.message_id ?? "";

  return (
    <div className="relative flex flex-1">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top_right,#17443a_0%,#092b28_60%)]" aria-hidden />

      <ResponsiveContainer
        wide
        className="relative grid w-full gap-6 py-28 lg:grid-cols-[minmax(0,3fr)_minmax(0,8fr)] lg:gap-10"
      >
        {/* ── Left: Portrait + context ─────────────────────────── */}
        <aside className="hidden lg:flex lg:flex-col lg:gap-4" aria-label="Margaret at a glance">
          <Portrait className="aspect-[4/5] w-full max-w-xs" decorative />
          <div className="surface-card p-4">
            <p className="kicker mb-1">Margaret</p>
            <p className="font-body text-sm text-forest-sage/90">
              82 · Room 14 · Riverside View
            </p>
            <p className="mt-2 font-body text-xs text-forest-sage/70">
              Politely declining a shower. Listen and respond at her pace.
            </p>
          </div>

          {/* ── Behaviour hint (trainer context, brief) ─── */}
          {state.phase === "active" && state.transcript.length > 1 && (
            <p className="rounded-xl border border-forest-mid/30 bg-forest-dark/50 px-3 py-2 font-body text-xs text-forest-sage/80">
              <span className="text-forest-sand">Last message: </span>
              {state.transcript[state.transcript.length - 1]?.role === "learner"
                ? state.transcript[state.transcript.length - 1]?.behaviour ?? "—"
                : state.transcript[state.transcript.length - 2]?.behaviour ?? "—"}
            </p>
          )}
        </aside>

        {/* ── Right: Conversation panel ────────────────────────── */}
        <main id="main-content" tabIndex={-1} className="outline-none flex flex-col gap-4">
          {/* ── Phase status pill */}
          <div className="flex items-center gap-3">
            <h1 className="sr-only">Speaking with Margaret</h1>
            <p
              role="status"
              aria-live="polite"
              aria-atomic="true"
              className="inline-flex items-center rounded-full border border-forest-mid/40 bg-forest-dark/70 px-4 py-1.5 font-body text-sm text-forest-sage backdrop-blur-sm"
            >
              {isSpeaking && (
                <Volume2 aria-hidden className="mr-2 h-3.5 w-3.5 text-forest-sand" />
              )}
              {PHASE_LABEL[state.phase] ?? "Conversation"}
            </p>
            {speech.status in SPEECH_STATUS_LABEL && (
              <p className="font-body text-xs text-forest-sage/80">
                {SPEECH_STATUS_LABEL[speech.status]}
              </p>
            )}
          </div>

          {/* ── Voice disclaimer (shown once per mount) ────── */}
          {speech.recognitionAvailable && state.phase === "active" && (
            <p className="rounded-lg border border-forest-mid/25 bg-forest-dark/40 px-3 py-2 font-body text-xs text-forest-sage/70">
              Voice recognition may use a vendor service and requires an internet
              connection and microphone permission. No audio is sent to the MARGARET
              server — only the recognised text, via your explicit send action.
            </p>
          )}

          {/* ── Start card ────────────────────────────────────── */}
          {(state.phase === "idle" || state.phase === "loading") && (
            <div className="surface-card p-8">
              <p className="kicker mb-4 text-forest-cream">Speaking with Margaret</p>              <p className="mb-6 max-w-[52ch] font-body text-forest-sage/90">
                Margaret is in Room 14. She would rather not shower today. Your
                task is to communicate with dignity and care — not to change her
                mind. Everything she says comes from the server; nothing is
                generated locally.
              </p>
              <Button
                onClick={() => void lifecycle.begin()}
                unavailableReason={
                  state.phase === "loading" ? "Starting session…" : undefined
                }
              >
                Begin Conversation
              </Button>
            </div>
          )}

          {/* ── Expired card ─────────────────────────────────── */}
          {state.phase === "expired" && (
            <div className="surface-card p-8">
              <h1 className="mb-4 text-forest-cream">This session has ended</h1>
              <p className="mb-6 max-w-[52ch] font-body text-forest-sage/90">
                The server no longer holds this session — the prototype stores
                everything in memory, so a backend restart or long pause clears
                it. Nothing was stored on your device beyond an opaque session
                identifier.
              </p>
              <Button onClick={() => void lifecycle.begin()}>Start a new conversation</Button>
            </div>
          )}

          {/* ── Error card ───────────────────────────────────── */}
          {state.phase === "error" && (
            <div className="surface-card p-8">
              <h1 className="mb-4 text-forest-cream">Session unavailable</h1>
              <Button onClick={() => void lifecycle.begin()}>Try again</Button>
            </div>
          )}

          {/* ── Transcript ───────────────────────────────────── */}
          {hasTranscript && (
            <div className="surface-card flex-1 p-5">
              <ol
                aria-label="Conversation transcript"
                aria-live="polite"
                aria-relevant="additions"
                className="list-none space-y-5 p-0"
              >
                {state.transcript.map((msg) => (
                  <Message
                    key={msg.message_id}
                    message={msg}
                    isLatestMargaret={msg.message_id === latestMargaretId}
                    onReplay={speech.replaySpeech}
                    synthStatus={speech.synthStatus}
                  />
                ))}
                {state.sending && (
                  <li className="flex items-center gap-2 text-forest-sage/60" aria-live="assertive">
                    <span
                      className="inline-block h-2 w-2 animate-pulse rounded-full bg-forest-sand"
                      aria-hidden
                    />
                    <span className="font-body text-xs">Margaret is responding…</span>
                  </li>
                )}
                <li ref={transcriptEndRef} aria-hidden />
              </ol>
            </div>
          )}

          {/* ── Synthesis blocked ─────────────────────────────── */}
          {speech.synthesisBlocked && (
            <StatusNotice>
              Audio playback was blocked. Press Replay to hear Margaret's last reply.
            </StatusNotice>
          )}

          {/* ── Error notice ─────────────────────────────────── */}
          {state.lastError && (
            <div role="alert">
              <StatusNotice>
                {state.lastError}
                {" "}
                <button
                  type="button"
                  onClick={lifecycle.dismissError}
                  className="underline underline-offset-4"
                >
                  Dismiss
                </button>
              </StatusNotice>
            </div>
          )}

          {/* ── Composer (active only) ───────────────────────── */}
          {state.phase === "active" && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSend();
              }}
              className="surface-card flex flex-col gap-3 p-4"
            >
              <label
                htmlFor="sim-input"
                className="sr-only"
              >
                Your message to Margaret
              </label>

              {/* Text area — shows interim voice transcript */}
              <textarea
                id="sim-input"
                value={
                  isListening && speech.interimTranscript
                    ? `${draft}${draft ? " " : ""}${speech.interimTranscript}`
                    : draft
                }
                maxLength={2000}
                rows={2}
                disabled={state.sending}
                aria-describedby="sim-input-hint"
                placeholder={
                  isListening
                    ? "Listening… your words will appear here."
                    : "Type your message, or use the microphone."
                }
                onChange={(e) => setDraft(e.target.value)}
                className="w-full resize-none rounded-xl border border-forest-mid/50 bg-forest-deepest/80 px-4 py-3 font-body text-sm text-forest-cream placeholder:text-forest-sage/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-forest-sand disabled:opacity-60"
              />
              <p id="sim-input-hint" className="font-body text-xs text-forest-sage/60">
                {isListening
                  ? "Interim text shown — press Send to submit after reviewing."
                  : "One message at a time. Retrying reuses the same message safely."}
              </p>

              {/* Controls row */}
              <div className="flex flex-wrap items-center gap-2">
                {/* Send */}
                <Button
                  type="submit"
                  unavailableReason={
                    state.sending
                      ? "Delivering your message…"
                      : !draft.trim()
                        ? "Write or speak a message first."
                        : undefined
                  }
                >
                  <Send aria-hidden className="h-4 w-4" />
                  {state.sending ? "Sending…" : "Send"}
                </Button>

                {/* Mic toggle — only when available */}
                {speech.recognitionAvailable && (
                  <button
                    type="button"
                    onClick={handleMicToggle}
                    disabled={state.sending}
                    aria-pressed={isListening}
                    aria-label={isListening ? "Stop listening" : "Start microphone"}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-4 py-2.5 font-body text-sm transition-colors ${
                      isListening
                        ? "border-forest-sand bg-forest-sand/15 text-forest-cream"
                        : "border-forest-mid/50 text-forest-sage hover:border-forest-sand"
                    } disabled:cursor-not-allowed disabled:opacity-50`}
                  >
                    {isListening ? (
                      <MicOff aria-hidden className="h-4 w-4" />
                    ) : (
                      <Mic aria-hidden className="h-4 w-4" />
                    )}
                    {isListening ? "Stop" : "Mic"}
                  </button>
                )}

                {/* Stop speaking */}
                {isSpeaking && (
                  <button
                    type="button"
                    onClick={speech.stopSpeaking}
                    aria-label="Stop Margaret speaking"
                    className="inline-flex items-center gap-1.5 rounded-full border border-forest-mid/50 px-4 py-2.5 font-body text-sm text-forest-sage hover:border-forest-sand"
                  >
                    <VolumeX aria-hidden className="h-4 w-4" />
                    Stop
                  </button>
                )}

                {/* Retry */}
                {state.pendingRetry && (
                  <Button
                    variant="secondary"
                    onClick={() => void lifecycle.send(state.pendingRetry!.text)}
                  >
                    <RotateCcw aria-hidden className="h-4 w-4" />
                    Retry
                  </Button>
                )}

                {/* Support */}
                <Button
                  variant="secondary"
                  onClick={handleRequestSupport}
                >
                  <HandHeart aria-hidden className="h-4 w-4" />
                  Request support
                </Button>

                {/* End */}
                <Button
                  variant="secondary"
                  onClick={() => void lifecycle.end()}
                >
                  <Square aria-hidden className="h-4 w-4" />
                  End session
                </Button>
              </div>
            </form>
          )}

          {/* ── Escalation panel ─────────────────────────────── */}
          {state.phase === "escalated" && (
            <EscalationPanel onEnd={() => void lifecycle.end()} />
          )}

          {/* ── Terminal panel ───────────────────────────────── */}
          {state.phase === "completed" && (
            <div className="surface-card p-6">
              <h2 className="mb-3 text-forest-cream">Session ended</h2>
              <p className="mb-4 font-body text-forest-sage/90">
                {state.turnCount} learner turn{state.turnCount === 1 ? "" : "s"} recorded.
                {state.evaluationPending
                  ? " The server will generate your evaluation shortly."
                  : " Evaluation is not available for this session."}
              </p>
              <StatusNotice tone="positive">
                Detailed feedback arrives in the next phase. Nothing is shown
                here because none has been produced for this session yet.
              </StatusNotice>
              {state.evaluationError && (
                <p className="mt-4 font-body text-sm text-forest-sage/80">
                  Evaluation note: {state.evaluationError}
                </p>
              )}
            </div>
          )}
        </main>
      </ResponsiveContainer>
    </div>
  );
}

/** ─── Escalation panel ──────────────────────────────────────── */
function EscalationPanel({ onEnd }: { onEnd: () => void }) {
  return (
    <div className="surface-card p-6" role="region" aria-label="Session paused">
      <h2 className="mb-3 text-forest-cream">Let's pause here</h2>
      <p className="mb-4 max-w-[54ch] font-body text-forest-sage/90">
        This exercise has been paused. No further messages can be sent in this
        session. If you need support, speak with your trainer or supervisor
        before continuing other training.
      </p>
      <p className="mb-6 max-w-[54ch] font-body text-xs text-forest-sage/70">
        This is a simulation tool, not a clinical service. No external service
        has been contacted on your behalf.
      </p>
      <Button onClick={onEnd}>End session</Button>
    </div>
  );
}
