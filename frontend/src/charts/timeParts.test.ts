/** Part 17: bar / line charts over a time part ("order_date@day_of_week"). */
import { describe, expect, it } from "vitest";
import type { ChartDataResult } from "../api.ts";
import { dimensionOptions } from "./dimensions.ts";
import { adaptToViz, defaultQuery, missingFor, type ChartState } from "./model.ts";
import { cartesianLayout } from "./options.ts";
import { DATASET } from "./testData.ts";

function chart(vizType: ChartState["vizType"], dimension: string): ChartState {
  const base = adaptToViz({ vizType: "table", query: defaultQuery(DATASET), display: {} }, vizType, DATASET);
  return { ...base, query: { ...base.query, time: null, dimensions: [dimension], series: null, metrics: ["count"] } };
}

const rows = (values: [number, number][]): ChartDataResult => ({
  columns: [
    { name: "order_date@day_of_week", type: "number", db_type: "integer" },
    { name: "count", type: "number", db_type: "bigint" },
  ],
  rows: values,
  row_count: values.length,
  truncated: false,
  duration_ms: 1,
  sql: "",
});

describe("time parts on the x axis", () => {
  // Sunday is the biggest: a value sort would put it first.
  const result = rows([[7, 90], [1, 10], [3, 30], [2, 20]]);

  it("bars and lines keep the natural order (Monday first) and show day names", () => {
    for (const viz of ["bar", "line", "area", "combo"] as const) {
      const layout = cartesianLayout(chart(viz, "order_date@day_of_week"), result, DATASET);
      expect(layout.categories).toEqual([1, 2, 3, 7]);
    }
    const option = cartesianLayout(chart("bar", "order_date@day_of_week"), result, DATASET).option;
    const xAxis = (Array.isArray(option.xAxis) ? option.xAxis[0] : option.xAxis) as { data?: unknown[] } | undefined;
    const yAxis = (Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis) as { data?: unknown[] } | undefined;
    const labels = xAxis?.data ?? yAxis?.data;
    expect(labels).toEqual(["Mon", "Tue", "Wed", "Sun"]);
  });

  it("an explicit sort still wins for bars", () => {
    const state = chart("bar", "order_date@day_of_week");
    const layout = cartesianLayout({ ...state, display: { ...state.display, sort: "value" } }, result, DATASET);
    expect(layout.categories).toEqual([7, 3, 2, 1]);
  });

  it("is a complete x axis for the editor, and only plain dates miss the hour", () => {
    expect(missingFor(chart("bar", "order_date@day_of_week"), DATASET)).toEqual([]);
    const values = dimensionOptions(DATASET.columns.filter((c) => c.is_temporal), {
      parts: ["day_of_week", "hour_of_day", "month_of_year"],
      raw: false,
    }).map((o) => o.value);
    expect(values).toEqual(["order_date@day_of_week", "order_date@month_of_year"]);
  });
});
