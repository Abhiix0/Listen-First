import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import App from "./App";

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

  it("offers unavailable sections only as disabled, explained controls", () => {
    render(<App />);
    const conversation = screen.getByRole("button", {
      name: /conversation/i,
    });
    expect(conversation.getAttribute("aria-disabled")).toBe("true");
    expect(conversation.getAttribute("title")).toMatch(/opens once/i);
    expect(() =>
      screen.getByRole("link", { name: /conversation/i }),
    ).toThrow();
  });
});
