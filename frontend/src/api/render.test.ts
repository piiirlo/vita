/** Part 19 round 2: the scheduler's chart pictures read through the render session. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchChartData, getChart } from "./charts.ts";
import { getDataset, getTimeExtent } from "./datasets.ts";
import { UNAUTHORIZED_EVENT } from "./http.ts";
import { openRender } from "./schedules.ts";
import { closeShared } from "./sharing.ts";

const BUNDLE = {
  key: "sess",
  mode: "images",
  chart_ids: [3],
  dashboard: null,
  charts: [{ id: 3, name: "By status" }],
  datasets: [{ id: 5, name: "Orders" }],
};

function mockFetch(status = 200) {
  const calls: { path: string; method: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      calls.push({ path, method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
      const body = path.endsWith("/open") ? BUNDLE : { columns: [], rows: [], row_count: 0 };
      return Promise.resolve(new Response(JSON.stringify(status === 200 ? body : { detail: "gone" }), { status }));
    }),
  );
  return calls;
}

afterEach(() => {
  closeShared();
  vi.unstubAllGlobals();
});

describe("render session", () => {
  it("opens the token once, then reads the run's charts through the session", async () => {
    const calls = mockFetch();
    const bundle = await openRender("tok");
    expect(bundle.chart_ids).toEqual([3]);
    expect(calls[0]).toMatchObject({ path: "/internal/render/tok/open", method: "POST" });

    // Charts and datasets come from the bundle, not the API.
    expect((await getChart(3)).name).toBe("By status");
    expect((await getDataset(5)).name).toBe("Orders");
    expect(calls).toHaveLength(1);

    await fetchChartData("bar", { dataset_id: 5, metrics: ["count"], dimensions: [] } as never, undefined, {
      cacheTtl: 0,
      tile: { chartId: 3, dashboardId: 0 },
    });
    expect(calls[1]).toMatchObject({ path: "/internal/render/session/sess/chart-data", method: "POST" });
    expect(calls[1]?.body).toMatchObject({ chart_id: 3, cache_ttl: 0 });

    await getTimeExtent(5, "order_date");
    expect(calls[2]?.path).toMatch(/^\/internal\/render\/session\/sess\/time-extent\?/);

    // Opening again (React's dev double effects) reuses the first open: the token works once.
    closeShared();
    expect((await openRender("tok")).key).toBe("sess");
    expect(calls.filter((c) => c.path.endsWith("/open"))).toHaveLength(1);
    expect((await getChart(3)).name).toBe("By status");
  });

  it("a used or expired token fails without sending anyone to the login page", async () => {
    mockFetch(410);
    const unauthorized = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, unauthorized);
    await expect(openRender("old")).rejects.toThrow("gone");
    window.removeEventListener(UNAUTHORIZED_EVENT, unauthorized);
    expect(unauthorized).not.toHaveBeenCalled();
  });
});
