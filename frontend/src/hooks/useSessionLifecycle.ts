import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ApiError } from "../types/api";
import type {
  CreateSessionResponseDto,
  SessionSnapshotDto,
  TranscriptMessageDto,
} from "../types/api";
import {
  clearStoredSessionId,
  storeSessionId,
} from "../session/sessionStore";

/**
 * Frontend session lifecycle.
 *
 * Authority rules implemented here:
 * - The backend snapshot is the only source of status/transcript truth; local
 *   state is a cache of the last authoritative response.
 * - One client_turn_id per logical send. It is generated once and retained
 *   across retries; a network retry never regenerates it.
 * - Every mutation result is applied behind a generation guard so a late or
 *   stale response can never overwrite newer state (e.g. after escalation or
 *   completion) or resurrect an ACTIVE composer.
 * - Support/end stay available while a turn is processing; the server owns the
 *   race resolution, and the client reconciles via GET afterwards.
 */

export type LifecyclePhase =
  | "idle"
  | "loading"
  | "active"
  | "escalated"
  | "completed"
  | "expired"
  | "error";

interface PendingRetry {
  clientTurnId: string;
  text: string;
}

interface LifecycleState {
  phase: LifecyclePhase;
  sessionId: string | null;
  transcript: TranscriptMessageDto[];
  turnCount: number;
  evaluationPending: boolean | null;
  evaluationError: string | null;
  lastError: string | null;
  sending: boolean;
  pendingRetry: PendingRetry | null;
}

const INITIAL_STATE: LifecycleState = {
  phase: "idle",
  sessionId: null,
  transcript: [],
  turnCount: 0,
  evaluationPending: null,
  evaluationError: null,
  lastError: null,
  sending: false,
  pendingRetry: null,
};

function newClientTurnId(): string {
  const uuid =
    globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
  return `clt_${uuid}`;
}

function phaseFor(status: SessionSnapshotDto["status"]): LifecyclePhase {
  if (status === "COMPLETED") return "completed";
  if (status === "ESCALATED") return "escalated";
  return "active";
}

export function useSessionLifecycle(options?: { sessionId?: string | null }) {
  const [state, setState] = useState<LifecycleState>(INITIAL_STATE);
  const generationRef = useRef(0);
  const phaseRef = useRef<LifecyclePhase>("idle");
  const creatingRef = useRef(false);
  const retryRef = useRef<PendingRetry | null>(null);
  const sessionIdRef = useRef<string | null>(options?.sessionId ?? null);

  const setPhase = useCallback((phase: LifecyclePhase) => {
    phaseRef.current = phase;
    setState((prev) => ({ ...prev, phase }));
  }, []);

  const absorbSnapshot = useCallback((snapshot: SessionSnapshotDto) => {
    sessionIdRef.current = snapshot.session_id;
    setPhase(phaseFor(snapshot.status));
    setState((prev) => ({
      ...prev,
      sessionId: snapshot.session_id,
      transcript: snapshot.transcript,
      turnCount: snapshot.turn_count,
      evaluationError: snapshot.evaluation_error,
      lastError: null,
    }));
  }, [setPhase]);

  const handleFailure = useCallback(
    (error: unknown, fallback: string) => {
      if (error instanceof ApiError && error.isNotFound) {
        clearStoredSessionId();
        sessionIdRef.current = null;
        retryRef.current = null;
        setPhase("expired");
        setState((prev) => ({
          ...prev,
          sessionId: null,
          pendingRetry: null,
          sending: false,
        }));
        return;
      }
      setState((prev) => ({ ...prev, lastError: fallback, sending: false }));
    },
    [setPhase],
  );

  // ── Create (exactly once per logical start) ────────────────────────────
  const begin = useCallback(async () => {
    if (creatingRef.current || sessionIdRef.current) return;
    creatingRef.current = true;
    const generation = ++generationRef.current;
    setPhase("loading");
    try {
      const created: CreateSessionResponseDto = await api.createSession();
      if (generationRef.current !== generation) return; // superseded
      storeSessionId(created.session_id);
      sessionIdRef.current = created.session_id;
      retryRef.current = null;
      setPhase("active");
      setState((prev) => ({
        ...prev,
        sessionId: created.session_id,
        transcript: [created.opening_message],
        turnCount: 0,
        evaluationPending: null,
        evaluationError: null,
        lastError: null,
        sending: false,
        pendingRetry: null,
      }));
    } catch (error) {
      if (generationRef.current !== generation) return;
      handleFailure(error, "The session could not be started. Try again.");
      setPhase("idle");
    } finally {
      creatingRef.current = false;
    }
  }, [handleFailure, setPhase]);

  // ── Authoritative resume ─────────────────────────────────────────────
  const resume = useCallback(async () => {
    const sessionId = sessionIdRef.current;
    if (!sessionId) return;
    const generation = ++generationRef.current;
    setPhase("loading");
    try {
      const snapshot = await api.getSession(sessionId);
      if (generationRef.current !== generation) return; // stale response
      absorbSnapshot(snapshot);
      storeSessionId(snapshot.session_id);
    } catch (error) {
      if (generationRef.current !== generation) return;
      handleFailure(error, "The session could not be loaded; it may have expired.");
      // handleFailure clears the session when it is definitively gone
      // (phase "expired"); otherwise fall back to a startable idle state.
      if (sessionIdRef.current) {
        setPhase("idle");
      }
    }
  }, [absorbSnapshot, handleFailure, setPhase]);

  // ── Send one logical turn ─────────────────────────────────────────────
  const send = useCallback(
    async (textInput: string) => {
      const text = textInput.trim();
      if (!text || phaseRef.current !== "active" || !sessionIdRef.current) {
        return;
      }
      const previous = retryRef.current;
      const attempt: PendingRetry =
        previous && previous.text === text
          ? previous // retry of a definitively failed send: same id
          : { clientTurnId: newClientTurnId(), text }; // new logical send

      retryRef.current = attempt;
      setState((prev) => ({
        ...prev,
        sending: true,
        lastError: null,
        pendingRetry: null,
      }));

      const sessionId = sessionIdRef.current;
      const generation = ++generationRef.current;
      try {
        const result = await api.sendTurn(
          sessionId,
          attempt.clientTurnId,
          text,
        );
        if (generationRef.current !== generation) {
          // Stale response: a support/end action or a newer request won.
          // Do not apply anything; reconcile against the server instead.
          await reconcile(sessionId, generation);
          return;
        }
        if (phaseRef.current !== "active") {
          // Terminal state arrived while this response was in flight.
          setState((prev) => ({ ...prev, sending: false }));
          return;
        }
        retryRef.current = null;
        setState((prev) => ({
          ...prev,
          sending: false,
          pendingRetry: null,
          lastError: null,
          transcript: [
            ...prev.transcript,
            result.learner_message,
            result.margaret_message,
          ],
          turnCount: prev.turnCount + 1,
        }));
      } catch (error) {
        if (generationRef.current !== generation) {
          await reconcile(sessionId, generation);
          return;
        }
        if (error instanceof ApiError && error.isNotFound) {
          handleFailure(error, "");
          return;
        }
        // Keep the turn id so the same logical send is retried, never a
        // duplicate logical turn.
        setState((prev) => ({
          ...prev,
          sending: false,
          pendingRetry: attempt,
          lastError:
            error instanceof ApiError && error.isRetryable
              ? "The reply could not be delivered. Retrying keeps your message and is safe."
              : "The reply could not be delivered. You can retry the same message.",
        }));
      }
    },
    // reconcile is defined below via ref to avoid ordering issues.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [handleFailure],
  );

  const reconcileRef = useRef<() => Promise<void>>(async () => {});

  const reconcile = useCallback(
    async (sessionId: string, generation: number) => {
      try {
        const snapshot = await api.getSession(sessionId);
        if (generationRef.current !== generation) return;
        absorbSnapshot(snapshot);
      } catch {
        /* Reconciliation is best-effort; UI stays on last good state. */
      }
    },
    [absorbSnapshot],
  );

  useEffect(() => {
    reconcileRef.current = async () => {
      const sessionId = sessionIdRef.current;
      if (!sessionId) return;
      const generation = ++generationRef.current;
      await reconcile(sessionId, generation);
    };
  }, [reconcile]);

  // ── Manual support (always available in active/error states) ─────────
  const requestSupport = useCallback(async () => {
    const sessionId = sessionIdRef.current;
    if (!sessionId) return;
    if (phaseRef.current !== "active" && phaseRef.current !== "error") return;
    const generation = ++generationRef.current;
    try {
      await api.escalateSession(sessionId, "Requested from trainer support");
      if (generationRef.current !== generation) return;
    } catch (error) {
      if (generationRef.current !== generation) return;
      handleFailure(error, "Support could not be requested. Try again.");
      return;
    }
    await reconcileRef.current();
  }, [handleFailure]);

  // ── End (works from active or escalated) ──────────────────────────────
  const end = useCallback(async () => {
    const sessionId = sessionIdRef.current;
    if (!sessionId) return;
    if (phaseRef.current !== "active" && phaseRef.current !== "escalated") {
      return;
    }
    const generation = ++generationRef.current;
    try {
      const result = await api.endSession(sessionId);
      if (generationRef.current !== generation) return;
      retryRef.current = null;
      setPhase("completed");
      setState((prev) => ({
        ...prev,
        sending: false,
        pendingRetry: null,
        evaluationPending: result.evaluation_pending,
        turnCount: result.turn_count,
      }));
    } catch (error) {
      if (generationRef.current !== generation) return;
      handleFailure(error, "The session could not be ended. Try again.");
      return;
    }
    await reconcileRef.current();
  }, [handleFailure, setPhase]);

  const dismissError = useCallback(() => {
    setState((prev) => ({ ...prev, lastError: null }));
  }, []);

  return { state, begin, resume, send, requestSupport, end, dismissError };
}
