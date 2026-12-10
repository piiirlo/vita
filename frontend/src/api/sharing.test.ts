/** Part 18: while a share link is open, the dashboard's data goes through the link. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchChartData, getChart } from "./charts.ts";
import { getColumnValues } from "./dashboards.ts";
import { getDataset, getTimeExtent } from "./datasets.ts";
import { UNAUTHORIZED_EVENT } from "./http.ts";
import { closeShared, openShared } from "./sharing.ts";

const BUNDLE = {
  dashboard: { id: 7, name: "Sales", layout: [], filters: [] },
  charts: [{ id: 3, name: "By status" }],
  datasets: [{ id: 5, name: "Orders" }],
  role: null,
};

function mockFetch(status = 200) {
  const paths: string[] = [];
  const bodies: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: RequestInit) => {
      paths.push(path);
      bodies.push(init?.body ? JSON.parse(String(init.body)) : null);
      const body = path.endsWith("/tok") ? BUNDLE : { columns: [], rows: [], row_count: 0, values: [] };
      return Promise.resolve(new Response(JSON.stringify(status === 200 ? body : { detail: "Log in" }), { status }));
    }),
  );
  return { paths, bodies };
}

afterEach(() => {
  closeShared();
  vi.unstubAllGlobals();
});

describe("share links", () => {
  it("serves the link's charts and datasets and routes data through it", async () => {
    const { paths, bodies } = mockFetch();
    await openShared("tok");
    expect(await getChart(3)).toEqual(BUNDLE.charts[0]);
    expect(await getDataset(5)).toEqual(BUNDLE.datasets[0]);
    await fetchChartData("bar", { dataset_id: 5 } as never, new AbortController().signal);
    await getColumnValues(5, "status", "", undefined, [], 7);
    await getTimeExtent(5, "order_date");
    expect(paths).toEqual([
      "/api/shared/tok",
      "/api/shared/tok/chart-data",
      "/api/shared/tok/values?column=status&dataset_id=5",
      "/api/shared/tok/time-extent?dataset_id=5&column=order_date",
    ]);
    expect(bodies[1]).not.toHaveProperty("run_id"); // no Stop through a link (needs a login)
  });

  it("goes back to the normal API once closed", async () => {
    const { paths } = mockFetch();
    await openShared("tok");
    closeShared();
    await getChart(3);
    expect(paths.at(-1)).toBe("/api/charts/3");
  });

  it("a members-only link without a login doesn't send anyone to the login page", async () => {
    mockFetch(401);
    const unauthorized = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, unauthorized);
    await expect(openShared("tok")).rejects.toMatchObject({ status: 401 });
    window.removeEventListener(UNAUTHORIZED_EVENT, unauthorized);
    expect(unauthorized).not.toHaveBeenCalled();
  });
});
