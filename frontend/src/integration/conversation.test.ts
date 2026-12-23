import { beforeEach, describe, expect, it, vi } from "vitest";
import { beginConversation } from "./conversation";
import { api } from "../api/client";
import type { CreateSessionResponseDto } from "../types/api";

vi.mock("../api/client", () => ({
  api: { createSession: vi.fn() },
}));

const created: CreateSessionResponseDto = {
  session_id: "sess_boundary",
  status: "ACTIVE",
  trainer_mode: false,
  created_at: "2026-12-23T14:30:00.000Z",
  opening_message: {
    message_id: "msg_open",
    role: "margaret",
    text: "Oh — hello, dear.",
    timestamp: "2026-12-23T14:30:00.000Z",
    behaviour: null,
  },
};

describe("beginConversation boundary", () => {
  beforeEach(() => {
    vi.mocked(api.createSession).mockReset();
  });

  it("returns the server-created session when the call succeeds", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const result = await beginConversation();
    expect(result.available).toBe(true);
    if (result.available) {
      expect(result.session.session_id).toBe("sess_boundary");
      expect(result.session.opening_message.text).toContain("hello");
    }
    expect(api.createSession).toHaveBeenCalledOnce();
  });

  it("reports unavailability honestly without creating anything when the call fails", async () => {
    vi.mocked(api.createSession).mockRejectedValue(
      new TypeError("fetch failed"),
    );
    const result = await beginConversation();
    expect(result.available).toBe(false);
    if (!result.available) {
      expect(result.reason).toMatch(/nothing was created on your behalf/i);
    }
  });
});
