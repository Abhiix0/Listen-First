import { api } from "../api/client";
import type { CreateSessionResponseDto } from "../types/api";

/**
 * Integration boundary for starting a conversation session.
 *
 * The backend (POST /api/v1/sessions) is the sole authority for session
 * state. The frontend never fabricates a session; this module performs the
 * single create call and reports typed outcomes so screens stay honest.
 */

export type BeginConversationResult =
  | { available: true; session: CreateSessionResponseDto }
  | { available: false; reason: string };

export async function beginConversation(): Promise<BeginConversationResult> {
  try {
    const session = await api.createSession();
    return { available: true, session };
  } catch {
    return {
      available: false,
      reason:
        "The session server could not be reached, so the conversation has " +
        "not started. Nothing was created on your behalf.",
    };
  }
}
