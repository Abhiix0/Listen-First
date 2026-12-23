import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, beforeEach } from "vitest";
import App from "./App";
import { api } from "./api/client";
import type { CreateSessionResponseDto } from "./types/api";

vi.mock("./api/client", () => ({
  api: {
    createSession: vi.fn(),
    getSession: vi.fn(),
    sendTurn: vi.fn(),
    escalateSession: vi.fn(),
    endSession: vi.fn(),
  },
}));

const openingMessage = {
  message_id: "msg_opening",
  role: "margaret" as const,
  text: "Oh — hello, dear. I wasn't expecting anyone just now.",
  timestamp: "2026-12-23T14:30:00.000Z",
  behaviour: null,
};

const createdSession: CreateSessionResponseDto = {
  session_id: "sess_created-1",
  status: "ACTIVE",
  trainer_mode: false,
  created_at: "2026-12-23T14:30:00.000Z",
  opening_message: openingMessage,
};

beforeEach(() => {
  vi.mocked(api.createSession).mockResolvedValue(createdSession);
  vi.mocked(api.getSession).mockResolvedValue({
    session_id: createdSession.session_id,
    status: "ACTIVE",
    trainer_mode: false,
    created_at: createdSession.created_at,
    last_activity_at: createdSession.created_at,
    turn_count: 0,
    behaviour_summary: { current: null, distribution: {} },
    evaluation: null,
    evaluation_error: null,
    transcript: [createdSession.opening_message],
  });
});

describe("App entry experience", () => {
  it("starts on the Welcome screen with its headline and CTA", () => {
    render(<App />);
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: /practice the conversation before it matters\./i,
      }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /meet margaret/i }),
    ).toBeTruthy();
  });

  it("exposes a skip link targeting the main landmark", () => {
    render(<App />);
    const skip = screen.getByRole("link", { name: /skip to main content/i });
    expect(skip.getAttribute("href")).toBe("#main-content");
  });

  it("navigates Welcome → Briefing via the CTA and back again", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("button", { name: /meet margaret/i }));

    expect(
      screen.getByRole("heading", { level: 1, name: /briefing/i }),
    ).toBeTruthy();
    expect(screen.getByText(/mild memory difficulties/i)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /^back$/i }));

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: /practice the conversation before it matters\./i,
      }),
    ).toBeTruthy();
  });

  it("creates exactly one session from the briefing CTA and opens the conversation screen", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("button", { name: /meet margaret/i }));
    await user.click(
      screen.getByRole("button", { name: /begin conversation/i }),
    );

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: /speaking with margaret/i,
      }),
    ).toBeTruthy();
    expect(await screen.findByText(openingMessage.text)).toBeTruthy();
    expect(api.createSession).toHaveBeenCalledExactlyOnceWith();
  });

  it("shows an honest failure notice when the session server cannot be reached", async () => {
    vi.mocked(api.createSession).mockRejectedValueOnce(
      new TypeError("fetch is not defined"),
    );
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("button", { name: /meet margaret/i }));
    await user.click(
      screen.getByRole("button", { name: /begin conversation/i }),
    );

    expect(
      screen.getByRole("status").textContent,
    ).toMatch(/nothing was created on your behalf/i);
    // Still on the briefing screen — no fabricated session was opened.
    expect(
      screen.getByRole("heading", { level: 1, name: /briefing/i }),
    ).toBeTruthy();
  });

  it("navigates through the floating nav and marks the active section", async () => {
    const user = userEvent.setup();
    render(<App />);

    const briefingNav = screen.getByRole("button", { name: /^briefing$/i });
    await user.click(briefingNav);
    expect(briefingNav.getAttribute("aria-current")).toBe("page");

    await user.click(screen.getByRole("button", { name: /^welcome$/i }));
    expect(
      screen.getByRole("button", { name: /^briefing$/i }).getAttribute(
        "aria-current",
      ),
    ).toBeNull();
  });

  it("offers the conversation screen from the nav and keeps feedback honestly disabled", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(
      screen.getByRole("button", { name: /^conversation$/i }),
    );
    expect(
      screen.getByRole("heading", { level: 1, name: /speaking with margaret/i }),
    ).toBeTruthy();

    const feedback = screen.getByRole("button", { name: /feedback/i });
    expect(feedback.getAttribute("aria-disabled")).toBe("true");
    expect(feedback.getAttribute("title")).toMatch(/after a conversation finishes/i);
    expect(() => screen.getByRole("link", { name: /feedback/i })).toThrow();
  });
});
