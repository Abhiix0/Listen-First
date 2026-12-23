/**
 * Opaque-session-id persistence.
 *
 * Only the server-owned session identifier is ever stored — never transcripts,
 * scores or any session content. Storage is treated as a hint for resuming,
 * never as authority: the backend snapshot decides what is true.
 */

const STORAGE_KEY = "margaret.session_id";

export function readStoredSessionId(): string | null {
  try {
    return globalThis.sessionStorage?.getItem(STORAGE_KEY) ?? null;
  } catch {
    return null;
  }
}

export function storeSessionId(sessionId: string): void {
  try {
    globalThis.sessionStorage?.setItem(STORAGE_KEY, sessionId);
  } catch {
    /* Storage unavailable (private mode); resume simply won't be offered. */
  }
}

export function clearStoredSessionId(): void {
  try {
    globalThis.sessionStorage?.removeItem(STORAGE_KEY);
  } catch {
    /* Nothing to clear. */
  }
}
