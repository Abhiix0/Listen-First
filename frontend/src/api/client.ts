import type {
  ApiErrorShape,
  CreateSessionResponseDto,
  EndSessionResponseDto,
  EscalateResponseDto,
  SessionSnapshotDto,
  TurnResponseDto,
} from "../types/api";
import { ApiError } from "../types/api";

/**
 * Typed API client.
 *
 * - Same-origin `/api/v1` requests: in development the Vite proxy forwards
 *   them to the backend; in deployment they ride the deployed origin. No
 *   secrets, keys or absolute provider URLs live here.
 * - Every call carries a timeout via AbortController and an X-Request-ID
 *   correlation header.
 * - Errors surface as typed ApiError instances; raw exception text and any
 *   server prompt material are never surfaced beyond the typed message.
 */

const BASE = "/api/v1";
const TIMEOUT_MS = 12_000;

function newRequestId(): string {
  const uuid =
    globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
  return `req_${uuid}`;
}

async function request<T>(
  path: string,
  method: "GET" | "POST",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  const requestSignal = signal
    ? anySignal(signal, controller.signal)
    : controller.signal;

  try {
    const response = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        "Content-Type": "application/json",
        "X-Request-ID": newRequestId(),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: requestSignal,
    });

    const text = await response.text();
    const parsed = text ? safeJson(text) : null;

    if (!response.ok) {
      const envelope = parsed as ApiErrorShape | null;
      if (envelope?.error) {
        throw new ApiError(
          response.status,
          envelope.error.code,
          envelope.error.message,
          envelope.error.request_id,
        );
      }
      throw new ApiError(
        response.status,
        "api_error",
        "The server responded in an unexpected format.",
        "req_unknown",
      );
    }

    return parsed as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    throw new ApiError(
      0,
      "network_error",
      "The session server could not be reached. Your message was kept and " +
        "can be retried safely.",
      "req_network",
    );
  } finally {
    clearTimeout(timer);
  }
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** Combines external cancellation with the internal timeout signal. */
function anySignal(a: AbortSignal, b: AbortSignal): AbortSignal {
  const controller = new AbortController();
  const forward = () => controller.abort();
  a.addEventListener("abort", forward, { once: true });
  b.addEventListener("abort", forward, { once: true });
  return controller.signal;
}

export const api = {
  createSession(learnerName?: string): Promise<CreateSessionResponseDto> {
    return request<CreateSessionResponseDto>("/sessions", "POST", {
      learner_name: learnerName ?? "Learner",
    });
  },

  getSession(sessionId: string): Promise<SessionSnapshotDto> {
    return request<SessionSnapshotDto>(
      `/sessions/${encodeURIComponent(sessionId)}`,
      "GET",
    );
  },

  sendTurn(
    sessionId: string,
    clientTurnId: string,
    text: string,
  ): Promise<TurnResponseDto> {
    return request<TurnResponseDto>(
      `/sessions/${encodeURIComponent(sessionId)}/turns`,
      "POST",
      { client_turn_id: clientTurnId, text },
    );
  },

  escalateSession(
    sessionId: string,
    reason?: string,
  ): Promise<EscalateResponseDto> {
    return request<EscalateResponseDto>(
      `/sessions/${encodeURIComponent(sessionId)}/escalate`,
      "POST",
      { reason },
    );
  },

  endSession(sessionId: string): Promise<EndSessionResponseDto> {
    return request<EndSessionResponseDto>(
      `/sessions/${encodeURIComponent(sessionId)}/end`,
      "POST",
      {},
    );
  },
};
