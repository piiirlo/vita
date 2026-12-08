/** Loading everything a chart needs to draw (chart editor and dashboard tiles alike). */
import { fetchChartData, type AppliedDashboardFilter, type CacheOptions, type ChartDataResult, type ChartQuery, type RangeKind } from "../api.ts";
import { localToday, previousRange } from "./display.ts";
import { chartRequests, type ChartState } from "./model.ts";

export type ChartData = {
  main: ChartDataResult;
  /** Big number trend line. */
  trend: ChartDataResult | null;
  /** Big number "vs previous period": the same metric over the period before the range. */
  previous: ChartDataResult | null;
  /** Donut: the metric over everything (its center label). Treemap: each outer box's value. */
  total?: ChartDataResult | null;
};

/** The big number query for the period before the one `main` covered (null: no comparison).
 * `rangeKind`: the range that was used, when a dashboard time filter replaced the chart's. */
export function previousQuery(
  state: ChartState,
  mainQuery: ChartQuery,
  main: ChartDataResult,
  today: string,
  rangeKind?: RangeKind,
): ChartQuery | null {
  if (state.vizType !== "big_number" || !state.display.compare_previous) return null;
  const time = mainQuery.time ?? (rangeKind ? { column: null, grain: null, range: { kind: rangeKind } } : null);
  if (!time) return null;
  const range = previousRange(rangeKind ?? time.range.kind, main.range_start, main.range_end, today);
  if (!range) return null;
  return { ...mainQuery, time: { ...time, grain: null, range: { kind: "custom", start: range.start, end: range.end } } };
}

/** What makes a chart need new data: the queries (and whether to compare). Display-only
 * options are not in it, so changing them never queries the database. */
export function dataKey(state: ChartState): string {
  const { main, trend, total } = chartRequests(state);
  const compare = state.vizType === "big_number" && Boolean(state.display.compare_previous);
  return JSON.stringify({ v: state.vizType, main, trend, total, compare });
}

/** Main result, trend and comparison. `cache`: the chart-data cache lifetime (default: the
 * chart's own `cache_ttl`, else 10 minutes) and whether to skip it ("Refresh").
 * `dashboardFilters`: a dashboard's filters that target this chart (every query gets them;
 * the comparison takes the period before the dashboard's time range instead of its own). */
export async function loadChartData(
  state: ChartState,
  signal: AbortSignal,
  cache: CacheOptions = {},
  today = localToday(),
  dashboardFilters: AppliedDashboardFilter[] = [],
): Promise<ChartData> {
  const options: CacheOptions = { ...cache, cacheTtl: cache.cacheTtl ?? state.display.cache_ttl ?? null, refresh: cache.refresh };
  const requests = chartRequests(state);
  const [main, trend, total] = await Promise.all([
    fetchChartData(state.vizType, requests.main, signal, options, dashboardFilters),
    requests.trend ? fetchChartData("line", requests.trend, signal, options, dashboardFilters) : Promise.resolve(null),
    // A failing donut total only loses the center label.
    requests.total
      ? fetchChartData(requests.totalViz ?? "big_number", requests.total, signal, options, dashboardFilters).catch(() => null)
      : Promise.resolve(null),
  ]);
  const timeFilter = dashboardFilters.find((f) => f.kind === "time" && main.dashboard_filters_applied?.includes(f.id));
  const query = previousQuery(state, requests.main, main, today, timeFilter?.time_range?.kind);
  const others = dashboardFilters.filter((f) => f.kind !== "time");
  // A failing comparison only loses the comparison, never the chart.
  const previous = query ? await fetchChartData("big_number", query, signal, options, others).catch(() => null) : null;
  if (signal.aborted) throw new DOMException("Aborted", "AbortError");
  return { main, trend, previous, total };
}

/** Cache lifetimes offered in the UI (seconds; 0 = don't cache). */
export const CACHE_TTLS: { value: number; label: string }[] = [
  { value: 0, label: "Off (always query)" },
  { value: 60, label: "1 minute" },
  { value: 300, label: "5 minutes" },
  { value: 600, label: "10 minutes" },
  { value: 1800, label: "30 minutes" },
  { value: 3600, label: "1 hour" },
  { value: 21_600, label: "6 hours" },
  { value: 86_400, label: "1 day" },
];
export const DEFAULT_CACHE_TTL = 600;
