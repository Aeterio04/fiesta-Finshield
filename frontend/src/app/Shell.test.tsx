import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { AppProviders } from "./providers";
import { AppRoutes } from "./Router";

function mockOverviewResponse(bankLabel: string, totalOpen: number) {
  return new Response(
    JSON.stringify({
      data: {
        status_facts: [bankLabel],
        active_global_model_version: "v0.3.0-smpl",
        latest_federated_job_id: "job-smpl-c3",
        splits: [],
        participants: [],
        alert_counts: { total_open: totalOpen, by_bank: {}, by_band: {} },
        pipeline_counts: {},
        honest_claims: [],
      },
      meta: {
        source: "mock",
        generated_at: "2022-09-08T12:00:00Z",
        run_id: null,
        model_version: "v0.3.0-smpl",
        seeds: [42],
        notes: ["Sample data active."],
      },
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

describe("Shell and role-scoped routing", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.scrollTo = vi.fn();
  });

  it("switches roles, clears query cache, hides forbidden nav items, and blocks direct URLs", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const role = headers["X-FinShield-Role"] ?? "bank_a";
      if (role === "security") {
        return mockOverviewResponse("Security Operator", 60);
      }
      return mockOverviewResponse("Bank A", 15);
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const clearSpy = vi.spyOn(qc, "clear");

    render(
      <MemoryRouter initialEntries={["/network"]}>
        <AppProviders queryClient={qc}>
          <AppRoutes />
        </AppProviders>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Network" })).toBeInTheDocument();
    expect(screen.getByText("Sample data")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Typology lab" })).toBeInTheDocument();

    const roleSelect = screen.getByLabelText("Demo role");
    fireEvent.change(roleSelect, { target: { value: "security" } });

    await waitFor(() => {
      expect(clearSpy).toHaveBeenCalled();
    });

    expect(screen.queryByRole("link", { name: "Network" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Typology lab" })).not.toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Not available for this role" }),
    ).toBeInTheDocument();

    vi.unstubAllGlobals();
  });
});
