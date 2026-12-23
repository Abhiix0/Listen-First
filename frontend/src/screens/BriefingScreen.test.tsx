import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BriefingScreen } from "./BriefingScreen";
import * as conversation from "../integration/conversation";

describe("BriefingScreen", () => {
  it("states the scenario, objectives and consent-first stance", () => {
    render(<BriefingScreen onBack={() => {}} />);

    expect(screen.getByText(/82, a former primary school teacher/i)).toBeTruthy();
    expect(screen.getByText(/she does not want/i)).toBeTruthy();
    expect(screen.getByText(/ask permission before acting/i)).toBeTruthy();
    expect(screen.getByText(/respect refusal/i)).toBeTruthy();
    expect(
      screen.getByText(/never on her compliance/i),
    ).toBeTruthy();
    expect(screen.getByText(/simulated character/i)).toBeTruthy();
  });

  it("labels voice and text paths and the manual trainer support", () => {
    render(<BriefingScreen onBack={() => {}} />);
    expect(screen.getByText(/speak or type/i)).toBeTruthy();
    expect(screen.getByText(/trainer support is available/i)).toBeTruthy();
  });

  it("reports honestly instead of fabricating a session when conversation is unavailable", async () => {
    const spy = vi
      .spyOn(conversation, "beginConversation")
      .mockResolvedValue({
        available: false,
        reason: "Wired in a later phase.",
      });

    const user = userEvent.setup();
    render(<BriefingScreen onBack={() => {}} />);

    await user.click(
      screen.getByRole("button", { name: /begin conversation/i }),
    );

    expect(spy).toHaveBeenCalledOnce();
    expect(screen.getByRole("status").textContent).toContain(
      "Wired in a later phase.",
    );
  });

  it("navigates back via the Back control", async () => {
    const onBack = vi.fn();
    const user = userEvent.setup();
    render(<BriefingScreen onBack={onBack} />);

    await user.click(screen.getByRole("button", { name: /^back$/i }));
    expect(onBack).toHaveBeenCalledOnce();
  });
});
