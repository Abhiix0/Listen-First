import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./client";
import { ApiError } from "../types/api";

type FetchMock = ReturnType<typeof vi.fn>;

function ok(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200 });
}

describe("typed API client", () => {
  let fetchMock: FetchMock;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns parsed DTOs on success", async () => {
    fetchMock.mockResolvedValueOnce(
      ok({ session_id: "sess_1", status: "ACTIVE" }),
    );
    const snapshot = await api.getSession("sess_1");
    expect(snapshot.session_id).toBe("sess_1");
  });

  it("sends the documented turn payload verbatim", async () => {
    fetchMock.mockResolvedValueOnce(
      ok({
        turn_id: "turn_1",
        client_turn_id: "clt_keep",
        learner_message: { message_id: "m1", role: "learner", text: "hi", timestamp: "t", behaviour: null },
        margaret_message: { message_id: "m2", role: "margaret", text: "hello", timestamp: "t", behaviour: null },
        session_status: "ACTIVE",
        trainer_hints: null,
      }),
    );

    await api.sendTurn("sess_1", "clt_keep", "hi");

    const [, init] = fetchMock.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      client_turn_id: "clt_keep",
      text: "hi",
    });
    // Same-origin relative base; no absolute provider URL, no secrets.
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/sessions/sess_1/turns");
    expect(String(init.headers)).not.toMatch(/key|token|authorization/i);
  });

  it("surfaces the typed error envelope as ApiError", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "turn_id_conflict",
            message: "This turn ID was already used with different text.",
            request_id: "req_9",
          },
        }),
        { status: 409 },
      ),
    );

    try {
      await api.sendTurn("sess_1", "clt_x", "hello");
      expect.unreachable("sendTurn should have thrown");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      const apiError = error as ApiError;
      expect(apiError.status).toBe(409);
      expect(apiError.code).toBe("turn_id_conflict");
      expect(apiError.requestId).toBe("req_9");
      expect(apiError.message).toMatch(/different text/i);
    }
  });

  it("maps malformed error bodies to a generic typed error", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response("<html>gateway</html>", { status: 502 }),
    );

    try {
      await api.endSession("sess_1");
      expect.unreachable("endSession should have thrown");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).code).toBe("api_error");
      expect((error as ApiError).status).toBe(502);
    }
  });

  it("maps network failure to a retryable typed error", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("network down"));

    try {
      await api.escalateSession("sess_1");
      expect.unreachable("escalateSession should have thrown");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      const apiError = error as ApiError;
      expect(apiError.status).toBe(0);
      expect(apiError.code).toBe("network_error");
      expect(apiError.isRetryable).toBe(true);
      expect(apiError.message).toMatch(/kept/i);
    }
  });
});
