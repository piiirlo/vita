/** Part 18: roles in the UI, and what dashboard tiles send so Viewers can load them. */
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchChartData } from "../api/charts.ts";
import { getColumnValues } from "../api/dashboards.ts";
import type { CurrentUser, Project } from "../api.ts";
import { AuthContext, type AuthValue } from "../auth/auth.ts";
import { ProjectContext, type ProjectContextValue } from "./projectContext.ts";
import { atLeast, useRole } from "./roles.ts";

afterEach(() => vi.unstubAllGlobals());

describe("roles", () => {
  it("ranks viewer < editor < owner; unknown is nothing", () => {
    expect(atLeast("owner", "editor")).toBe(true);
    expect(atLeast("editor", "editor")).toBe(true);
    expect(atLeast("viewer", "editor")).toBe(false);
    expect(atLeast(null, "viewer")).toBe(false);
  });

  function Show() {
    return <span>{useRole() ?? "loading"}</span>;
  }

  const user = (isAdmin: boolean): AuthValue => ({
    state: { status: "authenticated", user: { id: 2, username: "u", name: "U", email: null, is_admin: isAdmin, must_change_password: false } satisfies CurrentUser },
    loggedIn: () => undefined,
    logout: () => Promise.resolve(),
    error: null,
    retry: () => undefined,
  });
  const inProject = (project: Partial<Project> | null): ProjectContextValue => ({
    id: 1,
    project: project as Project | null,
    error: null,
    reload: () => undefined,
    crumb: null,
    setCrumb: () => undefined,
  });

  it("is the project's role, null while it loads; outside a project an admin owns", () => {
    const { rerender } = render(
      <AuthContext.Provider value={user(false)}>
        <ProjectContext.Provider value={inProject({ id: 1, role: "viewer" })}>
          <Show />
        </ProjectContext.Provider>
      </AuthContext.Provider>,
    );
    expect(screen.getByText("viewer")).toBeInTheDocument();
    rerender(
      <AuthContext.Provider value={user(false)}>
        <ProjectContext.Provider value={inProject(null)}>
          <Show />
        </ProjectContext.Provider>
      </AuthContext.Provider>,
    );
    expect(screen.getByText("loading")).toBeInTheDocument();
    rerender(
      <AuthContext.Provider value={user(true)}>
        <Show />
      </AuthContext.Provider>,
    );
    expect(screen.getByText("owner")).toBeInTheDocument();
  });
});

describe("dashboard tiles name their chart and dashboard", () => {
  function mockFetch() {
    const calls: { path: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((path: string, init?: RequestInit) => {
        calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : null });
        return Promise.resolve(new Response(JSON.stringify({ columns: [], rows: [], row_count: 0, values: [], truncated: false }), { status: 200 }));
      }),
    );
    return calls;
  }

  it("chart data carries chart_id and dashboard_id", async () => {
    const calls = mockFetch();
    const query = { dataset_id: 3, metrics: ["count"], dimensions: [], filters: [], time: null, order_by: null, row_limit: 100 };
    await fetchChartData("bar", query as never, undefined, { tile: { chartId: 7, dashboardId: 9 } });
    expect(calls[0]!.body).toMatchObject({ chart_id: 7, dashboard_id: 9 });
    await fetchChartData("bar", query as never);
    expect(calls[1]!.body).not.toHaveProperty("chart_id");
  });

  it("a values filter asks through its dashboard", async () => {
    const calls = mockFetch();
    await getColumnValues(3, "status", undefined, undefined, [], 9);
    expect(calls[0]!.path).toContain("dashboard_id=9");
  });
});
