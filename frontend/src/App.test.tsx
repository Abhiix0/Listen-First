import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("App shell", () => {
  it("renders the placeholder marker", () => {
    render(<App />);
    expect(screen.getByText(/care training simulation/i)).toBeTruthy();
  });
});
