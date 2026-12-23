import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useSessionLifecycle } from "./useSessionLifecycle";
import { api } from "../api/client";
import { ApiError } from "../types/api";
import type {
  CreateSessionResponseDto,
  EndSessionResponseDto,
  SessionSnapshotDto,
  TurnResponseDto,
} from "../types/api";

vi.mock("../api/client", () => ({
  api: {
    createSession: vi.fn(),
    getSession: vi.fn(),
    sendTurn: vi.fn(),
    escalateSession: vi.fn(),
    endSession: vi.fn(),
  },
}));

const opening = {
  message_id: "msg_open",
  role: "margaret" as const,
  text: "Oh — hello, dear.",
  timestamp: "2026-12-23T14:30:00.000Z",
  behaviour: null,
};

const created: CreateSessionResponseDto = {
  session_id: "sess_life",
  status: "ACTIVE",
  trainer_mode: false,
  created_at: "2026-12-23T14:30:00.000Z",
  opening_message: opening,
};

function snapshot(status: SessionSnapshotDto["status"]): SessionSnapshotDto {
  return {
    session_id: "sess_life",
    status,
    trainer_mode: false,
    created_at: "2026-12-23T14:30:00.000Z",
    last_activity_at: "2026-12-23T14:35:00.000Z",
    turn_count: 1,
    behaviour_summary: { current: null, distribution: {} },
    evaluation: null,
    evaluation_error: null,
    transcript: [opening],
  };
}

function turnResult(): TurnResponseDto {
  return {
    turn_id: "turn_1",
    client_turn_id: "clt_any",
    learner_message: {
      message_id: "msg_l",
      role: "learner",
      text: "Hello Margaret.",
      timestamp: "2026-12-23T14:31:00.000Z",
      behaviour: "RESPECTFUL",
    },
    margaret_message: {
      message_id: "msg_m",
      role: "margaret",
      text: "I'm quite alright, thank you.",
      timestamp: "2026-12-23T14:31:03.000Z",
      behaviour: null,
    },
    session_status: "ACTIVE",
    trainer_hints: null,
  };
}

const ended: EndSessionResponseDto = {
  session_id: "sess_life",
  status: "COMPLETED",
  ended_at: "2026-12-23T14:50:00.000Z",
  turn_count: 1,
  evaluation_pending: true,
};

function notFound(): ApiError {
  return new ApiError(404, "session_not_found", "gone", "req_x");
}

beforeEach(() => {
  vi.mocked(api.createSession).mockReset();
  vi.mocked(api.getSession).mockReset();
  vi.mocked(api.sendTurn).mockReset();
  vi.mocked(api.escalateSession).mockReset();
  vi.mocked(api.endSession).mockReset();
  globalThis.sessionStorage?.clear();
});

describe("useSessionLifecycle", () => {
  it("creates the session exactly once even when begin is invoked twice", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const { result } = renderHook(() => useSessionLifecycle());

    await act(async () => {
      await Promise.all([result.current.begin(), result.current.begin()]);
    });

    expect(api.createSession).toHaveBeenCalledOnce();
    expect(result.current.state.sessionId).toBe("sess_life");
    expect(result.current.state.phase).toBe("active");
    expect(result.current.state.transcript).toHaveLength(1);
  });

  it("retries a failed send with the SAME client_turn_id and commits once", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const sendTurn = vi.mocked(api.sendTurn);
    sendTurn.mockRejectedValueOnce(new ApiError(0, "network_error", "down", "req_n"));

    const { result } = renderHook(() => useSessionLifecycle());
    await act(async () => {
      await result.current.begin();
    });

    await act(async () => {
      await result.current.send("Hello Margaret.");
    });
    expect(result.current.state.pendingRetry).not.toBeNull();
    const firstId = sendTurn.mock.calls[0][1];

    sendTurn.mockResolvedValueOnce(turnResult());
    await act(async () => {
      await result.current.send("Hello Margaret.");
    });

    expect(sendTurn).toHaveBeenCalledTimes(2);
    expect(sendTurn.mock.calls[1][1]).toBe(firstId); // never regenerated
    const learnerTexts = result.current.state.transcript
      .filter((m) => m.role === "learner")
      .map((m) => m.text);
    expect(learnerTexts).toEqual(["Hello Margaret."]); // no duplicate pair
    expect(result.current.state.pendingRetry).toBeNull();
  });

  it("discards a stale turn response that resolves after the session ended", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.getSession).mockResolvedValue(snapshot("COMPLETED"));
    vi.mocked(api.endSession).mockResolvedValue(ended);
    vi.mocked(api.sendTurn).mockImplementation(
      () => new Promise<TurnResponseDto>(() => {}) as never,
    );

    const { result } = renderHook(() => useSessionLifecycle());
    await act(async () => {
      await result.current.begin();
    });

    let resolveTurn!: (value: TurnResponseDto) => void;
    vi.mocked(api.sendTurn).mockImplementationOnce(
      () =>
        new Promise<TurnResponseDto>((resolve) => {
          resolveTurn = resolve;
        }) as never,
    );

    let sending: Promise<void> = Promise.resolve();
    act(() => {
      sending = result.current.send("Late arriving message.");
    });
    await act(async () => {
      await result.current.end();
    });
    expect(result.current.state.phase).toBe("completed");

    await act(async () => {
      resolveTurn(turnResult());
      await sending;
    });

    // The late response never resurrects ACTIVE state or appends messages.
    expect(result.current.state.phase).toBe("completed");
    expect(result.current.state.sending).toBe(false);
    expect(
      result.current.state.transcript.some((m) => m.text === "Late arriving message."),
    ).toBe(false);
  });

  it("moves through support and end transitions and blocks sends afterwards", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.getSession)
      .mockResolvedValueOnce(snapshot("ESCALATED"))
      .mockResolvedValue(snapshot("COMPLETED"));
    vi.mocked(api.escalateSession).mockResolvedValue({
      session_id: "sess_life",
      status: "ESCALATED",
      escalated_at: "2026-12-23T14:40:00.000Z",
      reason: null,
      support_message: "Session paused.",
    });
    vi.mocked(api.endSession).mockResolvedValue(ended);

    const { result } = renderHook(() => useSessionLifecycle());
    await act(async () => {
      await result.current.begin();
    });

    await act(async () => {
      await result.current.requestSupport();
    });
    expect(result.current.state.phase).toBe("escalated");
    expect(api.escalateSession).toHaveBeenCalledExactlyOnceWith(
      "sess_life",
      expect.any(String),
    );

    await act(async () => {
      await result.current.send("Should be ignored.");
    });
    expect(api.sendTurn).not.toHaveBeenCalled();

    await act(async () => {
      await result.current.end();
    });
    expect(result.current.state.phase).toBe("completed");
    expect(result.current.state.evaluationPending).toBe(true);
  });

  it("marks an unresumable session expired and clears the stored opaque id", async () => {
    vi.mocked(api.getSession).mockRejectedValue(notFound());

    globalThis.sessionStorage.setItem("margaret.session_id", "sess_old");

    const { result } = renderHook(() =>
      useSessionLifecycle({ sessionId: "sess_old" }),
    );

    await act(async () => {
      await result.current.resume();
    });

    expect(result.current.state.phase).toBe("expired");
    expect(result.current.state.sessionId).toBeNull();
    // The opaque id hint is gone from storage (content check, not spy
    // mechanics, so storage polyfill differences cannot mask the outcome).
    expect(
      globalThis.sessionStorage.getItem("margaret.session_id"),
    ).toBeNull();
  });

  it("keeps a failed begin retryable without inventing a session", async () => {
    const createSession = vi.mocked(api.createSession);
    createSession.mockRejectedValueOnce(new ApiError(0, "network_error", "down", "req_n"));

    const { result } = renderHook(() => useSessionLifecycle());
    await act(async () => {
      await result.current.begin();
    });

    expect(result.current.state.phase).toBe("idle");
    expect(result.current.state.sessionId).toBeNull();
    expect(result.current.state.lastError).toMatch(/could not be started/i);

    createSession.mockResolvedValueOnce(created);
    await act(async () => {
      await result.current.begin();
    });
    await waitFor(() =>
      expect(result.current.state.phase).toBe("active"),
    );
    expect(result.current.state.sessionId).toBe("sess_life");
  });
});
