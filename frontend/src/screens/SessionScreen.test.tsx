import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SessionScreen } from "./SessionScreen";
import { api } from "../api/client";
import type {
  CreateSessionResponseDto,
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
  text: "Oh — hello, dear. I wasn't expecting anyone just now.",
  timestamp: "2026-12-23T14:30:00.000Z",
  behaviour: null,
};

const created: CreateSessionResponseDto = {
  session_id: "sess_screen",
  status: "ACTIVE",
  trainer_mode: false,
  created_at: "2026-12-23T14:30:00.000Z",
  opening_message: opening,
};

function snapshot(status: SessionSnapshotDto["status"]): SessionSnapshotDto {
  return {
    session_id: "sess_screen",
    status,
    trainer_mode: false,
    created_at: "2026-12-23T14:30:00.000Z",
    last_activity_at: "2026-12-23T14:35:00.000Z",
    turn_count: 1,
    behaviour_summary: { current: null, distribution: {} },
    evaluation: null,
    evaluation_error: null,
    transcript: [
      opening,
      {
        message_id: "msg_l",
        role: "learner",
        text: "Good morning Margaret.",
        timestamp: "2026-12-23T14:31:00.000Z",
        behaviour: "RESPECTFUL",
      },
      {
        message_id: "msg_m",
        role: "margaret",
        text: "I'm quite alright, thank you.",
        timestamp: "2026-12-23T14:31:03.000Z",
        behaviour: null,
      },
    ],
  };
}

const turnResult: TurnResponseDto = {
  turn_id: "turn_2",
  client_turn_id: "clt_2",
  learner_message: {
    message_id: "msg_l2",
    role: "learner",
    text: "Would you like some help freshening up today?",
    timestamp: "2026-12-23T14:32:00.000Z",
    behaviour: "RESPECTFUL",
  },
  margaret_message: {
    message_id: "msg_m2",
    role: "margaret",
    text: "I had a wash yesterday, didn't I?",
    timestamp: "2026-12-23T14:32:03.000Z",
    behaviour: null,
  },
  session_status: "ACTIVE",
  trainer_hints: null,
};

beforeEach(() => {
  vi.mocked(api.createSession).mockReset();
  vi.mocked(api.getSession).mockReset();
  vi.mocked(api.sendTurn).mockReset();
  vi.mocked(api.escalateSession).mockReset();
  vi.mocked(api.endSession).mockReset();
});

describe("SessionScreen lifecycle shell", () => {
  it("offers an honest start card and creates exactly one session on repeat clicks", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const user = userEvent.setup();
    render(<SessionScreen sessionId={null} onSessionStarted={() => {}} />);

    const begin = screen.getByRole("button", {
      name: /begin conversation/i,
    });
    await user.click(begin);
    await user.click(begin);

    expect(api.createSession).toHaveBeenCalledOnce();
    expect(screen.getByText(opening.text)).toBeTruthy();
  });

  it("resumes authoritative state from the server when arriving with a session id", async () => {
    vi.mocked(api.getSession).mockResolvedValue(snapshot("ACTIVE"));
    render(<SessionScreen sessionId="sess_screen" onSessionStarted={() => {}} />);

    expect(
      await screen.findByText(/I'm quite alright, thank you\./i),
    ).toBeTruthy();
    expect(api.getSession).toHaveBeenCalledExactlyOnceWith("sess_screen");
    expect(api.createSession).not.toHaveBeenCalled();
  });

  it("sends one logical turn through the composer and shows the server reply", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.sendTurn).mockResolvedValue(turnResult);
    const user = userEvent.setup();
    render(<SessionScreen sessionId={null} onSessionStarted={() => {}} />);

    await user.click(screen.getByRole("button", { name: /begin conversation/i }));

    const input = screen.getByLabelText(/your message to margaret/i);
    await user.type(input, "Would you like some help freshening up today?");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    expect(api.sendTurn).toHaveBeenCalledOnce();
    const [, turnId, text] = vi.mocked(api.sendTurn).mock.calls[0];
    expect(turnId).toMatch(/^clt_/);
    expect(text).toMatch(/freshening up/i);

    expect(
      await screen.findByText(/I had a wash yesterday/i),
    ).toBeTruthy();
  });

  it("keeps support available, then escalates and ends from the pause panel", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.escalateSession).mockResolvedValue({
      session_id: "sess_screen",
      status: "ESCALATED",
      escalated_at: "2026-12-23T14:40:00.000Z",
      reason: null,
      support_message: "Session paused.",
    });
    vi.mocked(api.getSession)
      .mockResolvedValueOnce(snapshot("ESCALATED"))
      .mockResolvedValue(snapshot("COMPLETED"));
    vi.mocked(api.endSession).mockResolvedValue({
      session_id: "sess_screen",
      status: "COMPLETED",
      ended_at: "2026-12-23T14:50:00.000Z",
      turn_count: 1,
      evaluation_pending: true,
    });

    const user = userEvent.setup();
    render(<SessionScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));

    await user.click(screen.getByRole("button", { name: /request support/i }));
    expect(
      await screen.findByRole("heading", { name: /session paused/i }),
    ).toBeTruthy();
    expect(
      screen.getByRole("status").textContent,
    ).toMatch(/support requested/i);

    await user.click(screen.getByRole("button", { name: /end session$/i }));
    expect(
      await screen.findByRole("heading", { name: /session ended/i }),
    ).toBeTruthy();
    // Honest terminal copy: pending evaluation announced, nothing invented.
    expect(screen.getByText(/server will generate your evaluation/i)).toBeTruthy();
    expect(screen.getByText(/nothing is shown here/i)).toBeTruthy();
    expect(screen.queryByText(/\b(10|[0-9])\s*\/\s*10\b/)).toBeNull();
  });

  it("explains expiry honestly and can start a fresh conversation", async () => {
    vi.mocked(api.getSession).mockRejectedValue(
      new (await import("../types/api")).ApiError(
        404,
        "session_not_found",
        "gone",
        "req_x",
      ),
    );
    vi.mocked(api.createSession).mockResolvedValue(created);

    const user = userEvent.setup();
    render(<SessionScreen sessionId="sess_gone" onSessionStarted={() => {}} />);

    expect(
      await screen.findByRole("heading", { name: /this session is gone/i }),
    ).toBeTruthy();

    await user.click(
      screen.getByRole("button", { name: /start a new conversation/i }),
    );
    expect(api.createSession).toHaveBeenCalledOnce();
    expect(await screen.findByText(opening.text)).toBeTruthy();
  });
});
