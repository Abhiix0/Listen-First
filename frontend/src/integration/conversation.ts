/**
 * Integration boundary for starting a conversation session.
 *
 * The backend (POST /api/v1/sessions) is the sole authority for session
 * state. The frontend never fabricates a session. Phase 03 wires this
 * module to the real request; until then it reports honestly that the
 * capability is unavailable so no screen can fake a live conversation.
 */

export type BeginConversationResult =
  | { available: true }
  | { available: false; reason: string };

export async function beginConversation(): Promise<BeginConversationResult> {
  return {
    available: false,
    reason:
      "The live conversation is not connected in this build yet. It opens " +
      "when the simulation phase is wired to the backend.",
  };
}
