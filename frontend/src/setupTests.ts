import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without global test hooks here, so RTL's automatic cleanup
// never registers. Mounts must not leak between tests.
afterEach(() => {
  cleanup();
});
