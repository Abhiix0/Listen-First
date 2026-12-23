import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BriefingScreen } from "./BriefingScreen";

describe("BriefingScreen", () => {
  it("states the scenario, objectives and consent-first stance", () => {
    render(
      <BriefingScreen onBack={() => {}} onBegin={async () => true} />,
    );

    expect(screen.getByText(/82, a former primary school teacher/i)).toBeTruthy();
    expect(screen.getByText(/she does not want/i)).toBeTruthy();
    expect(screen.getByText(/ask permission before acting/i)).toBeTruthy();
    expect(screen.getByText(/respect refusal/i)).toBeTruthy();
    expect(screen.getByText(/never on her compliance/i)).toBeTruthy();
    expect(screen.getByText(/simulated character/i)).toBeTruthy();
  });

  it("labels voice and text paths and the manual trainer support", () => {
    render(
      <BriefingScreen onBack={() => {}} onBegin={async () => true} />,
    );
    expect(screen.getByText(/speak or type/i)).toBeTruthy();
    expect(screen.getByText(/trainer support is available/i)).toBeTruthy();
  });

  it("delegates beginning to the boundary and stays honest when it refuses", async () => {
    const onBegin = vi.fn(async () => false);
    const user = userEvent.setup();
    render(<BriefingScreen onBack={() => {}} onBegin={onBegin} />);

    await user.click(
      screen.getByRole("button", { name: /begin conversation/i }),
    );

    expect(onBegin).toHaveBeenCalledOnce();
    expect(
      screen.getByRole("status").textContent,
    ).toMatch(/nothing was created on your behalf/i);
    // No fabricated transcript or session UI appeared on this screen.
    expect(() =>
      screen.getByRole("button", { name: /request support/i }),
    ).toThrow();
  });

  it("navigates back via the Back control", async () => {
    const onBack = vi.fn();
    const user = userEvent.setup();
    render(<BriefingScreen onBack={onBack} onBegin={async () => true} />);

    await user.click(screen.getByRole("button", { name: /^back$/i }));
    expect(onBack).toHaveBeenCalledOnce();
  });
});
