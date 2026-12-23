import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Button } from "./Button";
import { Portrait } from "./Portrait";
import { PORTRAIT_ALT, PORTRAIT_SRC } from "../assets/portrait";

describe("Button", () => {
  it("fires click handlers when available", async () => {
    const onClick = vi.fn();
    const user = userEvent.setup();
    render(<Button onClick={onClick}>Continue</Button>);

    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("renders an explained, non-activating control when unavailable", async () => {
    const onClick = vi.fn();
    const user = userEvent.setup();
    render(
      <Button unavailableReason="Not live yet." onClick={onClick}>
        Begin Conversation
      </Button>,
    );

    const button = screen.getByRole("button", {
      name: /begin conversation/i,
    });
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect(button.getAttribute("title")).toBe("Not live yet.");

    await user.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe("Portrait", () => {
  it("renders the single shared asset with meaningful alt text", () => {
    render(<Portrait />);
    const image = screen.getByRole("img");
    expect(image.getAttribute("src")).toBe(PORTRAIT_SRC);
    expect(image.getAttribute("alt")).toBe(PORTRAIT_ALT);
    expect(PORTRAIT_ALT).toMatch(/placeholder/i);
    expect(PORTRAIT_ALT).toMatch(/fictional/i);
  });

  it("exposes a labelled fallback when the asset fails to load", async () => {
    render(<Portrait />);
    fireEvent.error(screen.getByRole("img"));

    const fallback = await screen.findByRole("img", {
      name: /portrait could not be loaded/i,
    });
    expect(fallback).toBeTruthy();
    expect(screen.queryByAltText(/placeholder portrait graphic/i)).toBeNull();
  });

  it("collapses alt text when used decoratively", () => {
    const { container } = render(<Portrait decorative />);
    // An empty alt removes the element from the accessibility tree, so the
    // image is queried structurally rather than by role.
    const image = container.querySelector("img");
    expect(image).not.toBeNull();
    expect(image?.getAttribute("alt")).toBe("");
  });
});
