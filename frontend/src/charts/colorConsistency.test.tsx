/** The same chart gets the same colors wherever it is drawn: a dashboard tile (share links
 * use the same tile), the chart editor and a report image (RenderPage) all draw through
 * ChartView with the chart's id, so its colors don't depend on which other chart was drawn
 * first in the page (the report email showed a combo's bars in another color than the
 * dashboard did). */
import { render } from "@testing-library/react";
import type { EChartsOption } from "echarts";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChartDataResult } from "../api.ts";
import ChartView from "./ChartView.tsx";
import { clearTimeExtentCache } from "./extentCache.ts";
import { adaptToViz, defaultQuery, type ChartState } from "./model.ts";
import { PaletteContext } from "./PaletteContext.ts";
import { colorScopeFor, resetColorMemory, type EffectivePalette } from "./palette.ts";
import { DATASET } from "./testData.ts";

const drawn: EChartsOption[] = [];
vi.mock("./EChart.tsx", () => ({
  default: ({ option, label }: { option: EChartsOption; label: string }) => {
    drawn.push(option);
    return <div role="img" aria-label={label} />;
  },
}));

const result = (columns: string[], rows: unknown[][]): ChartDataResult => ({
  columns: columns.map((name) => ({ name, type: "string", db_type: "text" })),
  rows,
  row_count: rows.length,
  truncated: false,
  duration_ms: 1,
  sql: "",
});

function chart(viz: ChartState["vizType"], query: Partial<ChartState["query"]>): ChartState {
  const s = adaptToViz({ vizType: "table", query: defaultQuery(DATASET), display: {} }, viz, DATASET);
  return { ...s, query: { ...s.query, time: null, ...query } };
}

/** Each drawn series' color, by series name. */
function colors(option: EChartsOption): Record<string, unknown> {
  const series = (option.series ?? []) as { name?: string; itemStyle?: { color?: unknown }; lineStyle?: { color?: unknown }; color?: unknown }[];
  return Object.fromEntries<unknown>(series.map((s): [string, unknown] => [s.name ?? "", s.itemStyle?.color ?? s.lineStyle?.color ?? s.color]));
}

// "Sales and profit over time": a combo of two metrics (bars + a line on the right axis).
const COMBO = chart("combo", { metrics: ["count", "revenue"], dimensions: ["status"] });
const COMBO_ROWS = result(["status", "count", "revenue"], [["paid", 3, 12], ["open", 2, 8]]);
// Another chart of the same dataset, whose only series is "revenue".
const BAR = chart("bar", { metrics: ["revenue"], dimensions: ["channel"] });
const BAR_ROWS = result(["channel", "revenue"], [["web", 12], ["store", 8]]);

const AUDI: EffectivePalette = {
  source: "project",
  palette_id: 7,
  name: "Audi",
  colors: ["#bb0a30", "#2f3c47", "#8c9aa6", "#d0a85c"],
  dark_colors: ["#f1555d", "#808d99", "#a2afbb", "#e6be75"],
  value_colors: {},
};

/** Draws the charts in order in one page session (fresh color memory), as a page would. */
function page(palette: EffectivePalette, charts: { id: number; state: ChartState; rows: ChartDataResult }[]) {
  resetColorMemory();
  const wrap = (node: ReactNode) => <PaletteContext.Provider value={palette}>{node}</PaletteContext.Provider>;
  const out: Record<number, Record<string, unknown>> = {};
  for (const c of charts) {
    drawn.length = 0;
    const { unmount } = render(wrap(<ChartView state={c.state} result={c.rows} trend={null} dataset={DATASET} chartId={c.id} />));
    out[c.id] = colors(drawn.at(-1)!);
    unmount();
  }
  return out;
}

describe("one chart, one set of colors", () => {
  afterEach(() => {
    drawn.length = 0;
    clearTimeExtentCache();
    resetColorMemory();
  });

  it("a combo chart: the dashboard and the report render agree, whatever was drawn first", () => {
    // The dashboard drew the combo first; the report page drew the bar chart first.
    const dashboard = page(AUDI, [
      { id: 29, state: COMBO, rows: COMBO_ROWS },
      { id: 31, state: BAR, rows: BAR_ROWS },
    ]);
    const report = page(AUDI, [
      { id: 31, state: BAR, rows: BAR_ROWS },
      { id: 29, state: COMBO, rows: COMBO_ROWS },
    ]);
    expect(report[29]).toEqual(dashboard[29]);
    expect(report[31]).toEqual(dashboard[31]);
    // The palette's own order: the first series takes its first color.
    expect(dashboard[29]).toEqual({ Count: "#bb0a30", Revenue: "#2f3c47" });
  });

  it("a project palette with fixed value colors: the fixed color wins everywhere", () => {
    const palette = { ...AUDI, value_colors: { Revenue: "#1f4e9c" } };
    const dashboard = page(palette, [
      { id: 29, state: COMBO, rows: COMBO_ROWS },
      { id: 31, state: BAR, rows: BAR_ROWS },
    ]);
    const report = page(palette, [
      { id: 31, state: BAR, rows: BAR_ROWS },
      { id: 29, state: COMBO, rows: COMBO_ROWS },
    ]);
    expect(report).toEqual(dashboard);
    expect(dashboard[29]!.Revenue).toBe("#1f4e9c");
    expect(dashboard[29]!.Count).toBe("#bb0a30");
  });

  it("the scope is the chart's own, not the dataset's", () => {
    const base = { paletteKey: "p7", datasetId: 4, vizType: "combo", series: null, dimensions: ["status"] };
    expect(colorScopeFor({ ...base, chartId: 29 })).toBe("p7|chart:29|metrics");
    expect(colorScopeFor({ ...base, chartId: 31 })).not.toBe(colorScopeFor({ ...base, chartId: 29 }));
    expect(colorScopeFor({ ...base, chartId: null })).toBe("p7|new:4|metrics");
    expect(colorScopeFor({ ...base, chartId: 29, vizType: "pie", dimensions: ["region"] })).toBe("p7|chart:29|region");
  });
});
