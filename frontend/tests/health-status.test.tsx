import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HealthStatus } from "@/components/system/health-status";

describe("HealthStatus", () => {
  it("shows ok and degraded services with detail text", () => {
    render(
      <HealthStatus
        health={{
          status: "degraded",
          version: "0.1.0",
          checks: {
            database: { ok: true, detail: null },
            redis: { ok: true, detail: "PONG" },
            ollama: { ok: false, detail: null },
          },
        }}
      />,
    );
    expect(screen.getByText("degraded")).toBeInTheDocument();
    expect(within(screen.getByTestId("check-database")).getByText("OK")).toBeInTheDocument();
    expect(within(screen.getByTestId("check-redis")).getByText("PONG")).toBeInTheDocument();
    const ollama = screen.getByTestId("check-ollama");
    expect(within(ollama).getByText("Down")).toBeInTheDocument();
    expect(within(ollama).getByText(/ollama serve/)).toBeInTheDocument();
  });
});
