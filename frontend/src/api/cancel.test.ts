/** Part 17: aborting a user-DB query also asks the backend to stop it on the database. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { runQuery } from "./queries.ts";
import { fetchChartData } from "./charts.ts";
import { CANCEL_PATH } from "./http.ts";

type Call = { path: string; body: Record<string, unknown> };

/** fetch that answers the query only when `release` is called (or rejects on abort). */
function mockFetch() {
  const calls: Call[] = [];
  let release: () => void = () => undefined;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init: RequestInit) => {
      calls.push({ path, body: JSON.parse(String(init.body)) as Record<string, unknown> });
      if (path === CANCEL_PATH) return Promise.resolve(new Response(null, { status: 204 }));
      return new Promise<Response>((resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
        release = () => resolve(new Response(JSON.stringify({ columns: [], rows: [], row_count: 0 }), { status: 200 }));
      });
    }),
  );
  return { calls, release: () => release() };
}

afterEach(() => vi.unstubAllGlobals());

describe("stopping a query", () => {
  it("Stop sends the run id to the cancel endpoint", async () => {
    const { calls } = mockFetch();
    const controller = new AbortController();
    const run = runQuery(1, "SELECT pg_sleep(60)", 100, controller.signal);
    controller.abort();
    await expect(run).rejects.toThrow();
    const runId = calls[0]!.body.run_id;
    expect(runId).toMatch(/^run-[0-9a-f]{24}$/);
    expect(calls[1]).toEqual({ path: CANCEL_PATH, body: { run_id: runId } });
  });

  it("an abort after the query finished sends nothing", async () => {
    const { calls, release } = mockFetch();
    const controller = new AbortController();
    const run = fetchChartData("bar", { dataset_id: 1 } as never, controller.signal);
    release();
    await run;
    controller.abort(); // e.g. the tile unmounts later
    expect(calls.map((c) => c.path)).toEqual(["/api/chart-data"]);
    expect(calls[0]!.body.run_id).toMatch(/^run-/);
  });

  it("without a signal no run id is sent", async () => {
    const { calls, release } = mockFetch();
    const run = runQuery(1, "SELECT 1");
    release();
    await run;
    expect(calls[0]!.body).not.toHaveProperty("run_id");
  });
});
