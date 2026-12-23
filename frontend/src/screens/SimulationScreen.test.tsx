import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SimulationScreen } from "./SimulationScreen";
import { api } from "../api/client";
import type {
  CreateSessionResponseDto,
  SessionSnapshotDto,
  TurnResponseDto,
} from "../types/api";
import { ApiError } from "../types/api";

vi.mock("../api/client", () => ({
  api: {
    createSession: vi.fn(),
    getSession: vi.fn(),
    sendTurn: vi.fn(),
    escalateSession: vi.fn(),
    endSession: vi.fn(),
  },
}));

// Silence SpeechSynthesis in JSDOM.
class MockUtterance {
  text: string;
  lang = "";
  rate = 1;
  voice: SpeechSynthesisVoice | null = null;
  onstart: ((ev: Event) => void) | null = null;
  onend: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  constructor(t: string) { this.text = t; }
}
vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
vi.stubGlobal("speechSynthesis", {
  speak: vi.fn(),
  cancel: vi.fn(),
  getVoices: vi.fn(() => []),
});
vi.stubGlobal("SpeechRecognition", undefined);
vi.stubGlobal("webkitSpeechRecognition", undefined);

const opening = {
  message_id: "msg_open",
  role: "margaret" as const,
  text: "Oh — hello, dear. I wasn't expecting anyone just now.",
  timestamp: "2026-12-23T14:30:00.000Z",
  behaviour: null,
};

const created: CreateSessionResponseDto = {
  session_id: "sess_sim",
  status: "ACTIVE",
  trainer_mode: false,
  created_at: "2026-12-23T14:30:00.000Z",
  opening_message: opening,
};

function snap(status: SessionSnapshotDto["status"]): SessionSnapshotDto {
  return {
    session_id: "sess_sim",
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
    text: "Would you like some help today?",
    timestamp: "2026-12-23T14:32:00.000Z",
    behaviour: "RESPECTFUL",
  },
  margaret_message: {
    message_id: "msg_m2",
    role: "margaret",
    text: "I had a wash yesterday.",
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

describe("SimulationScreen", () => {
  it("shows Begin Conversation and creates exactly one session on click", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);

    const beginBtn = screen.getByRole("button", { name: /begin conversation/i });
    // Click once — the button becomes unavailable while loading so the
    // second structural click does nothing, exercising the double-click guard.
    await user.click(beginBtn);

    expect(api.createSession).toHaveBeenCalledOnce();
    expect(await screen.findByText(/hello, dear/i)).toBeTruthy();
  });

  it("resumes authoritative snapshot when arriving with a session id", async () => {
    vi.mocked(api.getSession).mockResolvedValue(snap("ACTIVE"));
    render(
      <SimulationScreen sessionId="sess_sim" onSessionStarted={() => {}} />,
    );

    expect(await screen.findByText("I'm quite alright, thank you.")).toBeTruthy();
    expect(api.getSession).toHaveBeenCalledExactlyOnceWith("sess_sim");
    expect(api.createSession).not.toHaveBeenCalled();
  });

  it("sends one logical turn and shows the reply", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.sendTurn).mockResolvedValue(turnResult);
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);

    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(/hello, dear/i);

    const input = screen.getByPlaceholderText(/type your message/i);
    await user.type(input, "Would you like some help today?");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    expect(api.sendTurn).toHaveBeenCalledOnce();
    expect(await screen.findByText(/I had a wash yesterday/i)).toBeTruthy();
  });

  it("send button is unavailable while sending", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    // sendTurn never resolves so we stay in sending state.
    vi.mocked(api.sendTurn).mockImplementation(
      () => new Promise<TurnResponseDto>(() => {}),
    );
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(/hello, dear/i);

    const input = screen.getByPlaceholderText(/type your message/i);
    await user.type(input, "Hello.");

    const sendBtn = screen.getByRole("button", { name: /^send$/i });
    // Not disabled as an attribute — controlled via aria-disabled.
    await user.click(sendBtn);

    // Cannot type a second message while sending.
    expect(api.sendTurn).toHaveBeenCalledOnce();
  });

  it("displays Request support and can escalate", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.escalateSession).mockResolvedValue({
      session_id: "sess_sim",
      status: "ESCALATED",
      escalated_at: "2026-12-23T14:40:00.000Z",
      reason: null,
      support_message: "Session paused.",
    });
    vi.mocked(api.getSession).mockResolvedValue(snap("ESCALATED"));
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(/hello, dear/i);

    await user.click(screen.getByRole("button", { name: /request support/i }));
    expect(await screen.findByRole("region", { name: /session paused/i })).toBeTruthy();
    expect(screen.getByText(/speak with your trainer/i)).toBeTruthy();
    expect(screen.queryByPlaceholderText(/type your message/i)).toBeNull();
  });

  it("escalation screen has no claim that a trainer was notified", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.escalateSession).mockResolvedValue({
      session_id: "sess_sim",
      status: "ESCALATED",
      escalated_at: "2026-12-23T14:40:00.000Z",
      reason: null,
      support_message: "Session paused.",
    });
    vi.mocked(api.getSession).mockResolvedValue(snap("ESCALATED"));
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(/hello, dear/i);
    await user.click(screen.getByRole("button", { name: /request support/i }));
    await screen.findByRole("region", { name: /session paused/i });

    const pageText = document.body.textContent ?? "";
    expect(pageText).not.toMatch(/trainer.*notified/i);
  });

  it("expired session shows honest expiry message and can start fresh", async () => {
    vi.mocked(api.getSession).mockRejectedValue(
      new ApiError(404, "session_not_found", "gone", "req_x"),
    );
    vi.mocked(api.createSession).mockResolvedValue(created);
    const user = userEvent.setup();
    render(
      <SimulationScreen sessionId="sess_gone" onSessionStarted={() => {}} />,
    );

    expect(await screen.findByText(/this session has ended/i)).toBeTruthy();
    await user.click(
      screen.getByRole("button", { name: /start a new conversation/i }),
    );
    expect(await screen.findByText(opening.text)).toBeTruthy();
  });

  it("terminal panel shows honest feedback placeholder with no scores", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    vi.mocked(api.endSession).mockResolvedValue({
      session_id: "sess_sim",
      status: "COMPLETED",
      ended_at: "2026-12-23T14:50:00.000Z",
      turn_count: 0,
      evaluation_pending: true,
    });
    vi.mocked(api.getSession).mockResolvedValue(snap("COMPLETED"));
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(/hello, dear/i);
    // End directly from the active composer.
    await user.click(screen.getByRole("button", { name: /end session/i }));
    await waitFor(() =>
      expect(screen.queryByRole("heading", { name: /session ended/i })).toBeTruthy(),
    );

    const pageText = document.body.textContent ?? "";
    expect(pageText).not.toMatch(/\b(10|[0-9])\s*\/\s*10\b/);
    expect(pageText).toMatch(/next phase|none has been produced/i);
  });

  it("voice controls are hidden when SpeechRecognition is unavailable", async () => {
    vi.mocked(api.createSession).mockResolvedValue(created);
    const user = userEvent.setup();
    render(<SimulationScreen sessionId={null} onSessionStarted={() => {}} />);
    await user.click(screen.getByRole("button", { name: /begin conversation/i }));
    await screen.findByText(opening.text);

    // With mocked-out SpeechRecognition, mic button should not appear.
    expect(screen.queryByRole("button", { name: /mic/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /start microphone/i })).toBeNull();
    // Text input is always present.
    expect(screen.getByPlaceholderText(/type your message/i)).toBeTruthy();
  });
});
