/** Result rows -> ECharts options for bar, line, area, combo, pie and the big-number trend.
 * Pure functions. */
import type { BarSeriesOption, EChartsOption, LineSeriesOption, SeriesOption } from "echarts";
import type { ChartDataResult, Dataset, MetricRef } from "../api.ts";
import { hasTimeAxis, incompleteBuckets, metricFormatter, planLabels, type Coverage, type LabelPlan } from "./display.ts";
import { bucketGrain, categoryLabel, toNumber } from "./format.ts";
import { isTimePart, splitDim } from "./dimensions.ts";
import { assignSlots, CATEGORICAL_MAX, foldSeries, type ResolvedPalette } from "./palette.ts";
import { colorRules, pickSeriesColor, ruleFor, ruleMarker, ruledItem, rulesApply, type ToneColors } from "./colorRules.ts";
import { dimensionLabel, metricLabel, metricName, type ChartState, type ComboSeries, type DisplayOptions } from "./model.ts";

export type PivotSeries = {
  /** Legend name, e.g. "Revenue" or "web · Revenue" (before renames). */
  name: string;
  metric: MetricRef;
  values: (number | null)[];
};

export type Pivoted = {
  /** Raw x values (time buckets or dimension values), in display order. */
  categories: unknown[];
  series: PivotSeries[];
};

const key = (v: unknown) => (v === null || v === undefined ? "\u0000null" : String(v));

/** Rows like [x, series?, metric1, metric2, ...] -> one series per (series value x metric). */
export function pivot(
  result: ChartDataResult,
  xColumn: string,
  seriesColumn: string | null,
  metrics: MetricRef[],
  dataset: Dataset | null,
): Pivoted {
  const index = (name: string) => result.columns.findIndex((c) => c.name === name);
  const xi = index(xColumn);
  const si = seriesColumn ? index(seriesColumn) : -1;
  const metricIndexes = metrics.map((m) => index(metricName(m)));

  const categories: unknown[] = [];
  const categoryPos = new Map<string, number>();
  const seriesValues: unknown[] = [];
  const seriesPos = new Map<string, number>();
  for (const row of result.rows) {
    const x = row[xi];
    if (!categoryPos.has(key(x))) {
      categoryPos.set(key(x), categories.length);
      categories.push(x);
    }
    const s = si >= 0 ? row[si] : null;
    if (!seriesPos.has(key(s))) {
      seriesPos.set(key(s), seriesValues.length);
      seriesValues.push(s);
    }
  }

  const series: PivotSeries[] = [];
  for (const s of seriesValues) {
    metrics.forEach((metric) => {
      const label = metricLabel(metric, dataset);
      const shown = dimensionLabel(s, seriesColumn, dataset);
      const name = si < 0 ? label : metrics.length > 1 ? `${shown} · ${label}` : shown;
      series.push({ name, metric, values: categories.map(() => null) });
    });
  }
  for (const row of result.rows) {
    const c = categoryPos.get(key(row[xi]))!;
    const s = seriesPos.get(key(si >= 0 ? row[si] : null))!;
    metricIndexes.forEach((mi, m) => {
      series[s * metrics.length + m]!.values[c] = toNumber(row[mi]);
    });
  }
  return { categories, series };
}

/** Bar sorting: by the total of the first metric (largest first), or by label. */
export function sortCategories(
  p: Pivoted,
  by: "value" | "label",
  firstMetric: MetricRef,
  labelOf?: (value: unknown) => string,
): Pivoted {
  const order = p.categories.map((_, i) => i);
  if (by === "label" && labelOf) {
    // By the shown label (value labels apply), numbers in numeric order; (empty) last.
    order.sort((a, b) => {
      const va = p.categories[a];
      const vb = p.categories[b];
      if (va === null || va === undefined || vb === null || vb === undefined) return compareLabels(va, vb);
      return compareLabels(labelOf(va), labelOf(vb));
    });
  } else if (by === "value") {
    const name = metricName(firstMetric);
    const total = (i: number) =>
      p.series.filter((s) => metricName(s.metric) === name).reduce((sum, s) => sum + (s.values[i] ?? 0), 0);
    order.sort((a, b) => total(b) - total(a));
  } else {
    order.sort((a, b) => compareLabels(p.categories[a], p.categories[b]));
  }
  return {
    categories: order.map((i) => p.categories[i]),
    series: p.series.map((s) => ({ ...s, values: order.map((i) => s.values[i] ?? null) })),
  };
}

function compareLabels(a: unknown, b: unknown): number {
  if (a === null || a === undefined) return 1; // (empty) last
  if (b === null || b === undefined) return -1;
  const na = toNumber(a);
  const nb = toNumber(b);
  if (na !== null && nb !== null) return na - nb;
  return String(a).localeCompare(String(b));
}

/** Series order: as the data came (default), biggest total first, or by name. */
/** How many series get their own color (the Vita palette: 8; a client palette: its colors
 * and their tints / shades, up to 12). */
export function paletteSize(ctx: DrawContext): number {
  return ctx.palette?.categorical.length ?? CATEGORICAL_MAX;
}

/** Whether a metric's values add up (sum / count), so folded series can be summed. */
function additive(metric: MetricRef | undefined): boolean {
  if (metric === undefined) return false;
  if (typeof metric === "string") return metric === "count";
  return "aggregate" in metric && (metric.aggregate === "SUM" || metric.aggregate === "COUNT");
}

export function sortSeries(series: PivotSeries[], by: DisplayOptions["series_sort"]): PivotSeries[] {
  if (!by || by === "default") return series;
  const total = (s: PivotSeries) => s.values.reduce<number>((sum, v) => sum + (v ?? 0), 0);
  return [...series].sort((a, b) => (by === "value" ? total(b) - total(a) : compareLabels(a.name, b.name)));
}

/** The shown name of a series (renamed in Customize, else its own). */
export const seriesLabel = (name: string, display: DisplayOptions) => display.series_labels?.[name]?.trim() || name;

/** Things the chart needs from the page: real colors, its size and where the data is. */
export type DrawContext = {
  /** Resolved --series-N colors (needed for single colors and incomplete periods). */
  colors?: string[];
  /** The whole resolved palette (gray "Other", sequential and diverging scales). */
  palette?: ResolvedPalette;
  /** What makes the series (dataset + column / metrics): colors follow values inside it. */
  colorScope?: string;
  /** Text color for value labels. */
  labelColor?: string;
  /** Width of the chart in px (unknown: every label kept, unrotated). */
  width?: number;
  /** Time range and data extent, to mark incomplete first / last periods. */
  coverage?: Coverage;
  /** Other resolved token colors (canvas can't read CSS variables). */
  tokens?: Partial<Record<DrawToken, string>>;
};

/** Token colors a chart may need besides the series palette. */
export type DrawToken =
  | "text"
  | "muted"
  | "border"
  | "band"
  | "danger"
  | "warning"
  | "success"
  | "accent"
  | "surface"
  | "sunken"
  | "tint"
  /** Quiet data (comparison series, the previous period). */
  | "data";

type TooltipItem = {
  axisValueLabel?: string;
  name?: string;
  dataIndex: number;
  seriesId?: string;
  seriesIndex: number;
  marker: string;
  seriesName: string;
  value: unknown;
  /** 100% stacked: the item is { value: share, raw: the real value }. */
  data?: unknown;
};

const PARTIAL_ID = "partial:";

function tooltipFormatter(
  formatters: ((v: unknown) => string)[],
  partial: Set<number>,
  titles?: string[],
  rawFormatters?: ((v: unknown) => string)[],
) {
  return (params: unknown): string => {
    const items = (Array.isArray(params) ? params : [params]) as TooltipItem[];
    const first = items[0];
    const title = (first && titles?.[first.dataIndex]) ?? first?.axisValueLabel ?? first?.name ?? "";
    const note = first && partial.has(first.dataIndex) ? ` <i>· Incomplete period</i>` : "";
    const lines = items
      .filter((i) => i.value !== null && i.value !== undefined && !i.seriesId?.startsWith(PARTIAL_ID))
      .map((i) => {
        const format = formatters[i.seriesIndex] ?? ((v: unknown) => String(v));
        const raw = rawFormatters?.[i.seriesIndex] && typeof i.data === "object" && i.data !== null ? (i.data as { raw?: unknown }).raw : undefined;
        const extra = raw === undefined ? "" : ` (${escapeHtml(rawFormatters![i.seriesIndex]!(raw))})`;
        return `${i.marker}${escapeHtml(i.seriesName)}: <b>${escapeHtml(format(i.value))}</b>${extra}`;
      });
    return [escapeHtml(title) + note, ...lines].join("<br/>");
  };
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

const GRID = { left: 16, right: 24, top: 48, bottom: 16, containLabel: true };
/** So two or three bars don't fit the whole chart. */
export const BAR_MAX_WIDTH = 48;
/** Lighter bars for incomplete periods (with a dashed outline, so it isn't color alone). */
const PARTIAL_OPACITY = 0.45;

export type CartesianLayout = {
  option: EChartsOption;
  labels: LabelPlan;
  seriesNames: string[];
  partial: Set<number>;
  /** Raw x values in axis order (a click's dataIndex points here). */
  categories: unknown[];
};

/** Combo: how a metric is drawn (default: the first one bars, the others lines; left axis). */
export function comboSeries(display: DisplayOptions, name: string, index: number): ComboSeries {
  return display.combo?.[name] ?? { type: index === 0 ? "bar" : "line", axis: "left" };
}

/** 100% stacked: each value as a share (0-100) of its period's total across the series. */
export function shares(series: (number | null)[][]): (number | null)[][] {
  const totals = (series[0] ?? []).map((_, ci) => series.reduce((sum, values) => sum + Math.abs(values[ci] ?? 0), 0));
  return series.map((values) => values.map((v, ci) => (v === null ? null : totals[ci] ? (Math.abs(v) / totals[ci]) * 100 : 0)));
}

/** The ECharts option for a bar / line chart, plus what the page shows around it. */
export function cartesianLayout(state: ChartState, result: ChartDataResult, dataset: Dataset | null, ctx: DrawContext = {}): CartesianLayout {
  const { query, display, vizType } = state;
  const grain = query.time?.grain ?? null;
  const timeAxis = hasTimeAxis(state);
  const xColumn = timeAxis ? query.time!.column! : (query.dimensions[0] ?? "");
  let pivoted = pivot(result, xColumn, query.series, query.metrics, dataset);
  // A time part ("@day_of_week", Part 17) is in its natural order (Monday first) unless the
  // bar chart asks for another sort.
  const timePart = !timeAxis && isTimePart(splitDim(xColumn, dataset).part);
  if ((vizType === "bar" || vizType === "combo") && !timeAxis && query.metrics[0]) {
    // "label" without a label function = the raw values' order (1 = Monday ... 7).
    pivoted = sortCategories(pivoted, display.sort ?? (timePart ? "label" : "value"), query.metrics[0]);
  }
  if ((vizType === "line" || vizType === "area") && timePart && query.metrics[0]) {
    pivoted = sortCategories(pivoted, "label", query.metrics[0]);
  } else if ((vizType === "line" || vizType === "area") && !timeAxis && query.metrics[0]) {
    // Line / area over a dimension: ordered categories, by their label.
    pivoted = sortCategories(pivoted, "label", query.metrics[0], (v) => dimensionLabel(v, xColumn, dataset));
  }
  // Over 8 series the smallest fold into a gray "Other" (summed when the metric adds up).
  const folded = foldSeries(sortSeries(pivoted.series, display.series_sort), additive(query.metrics[0]), paletteSize(ctx));
  const ordered = folded.series;
  const partial = timeAxis ? incompleteBuckets(pivoted.categories, bucketGrain(grain), ctx.coverage ?? {}) : new Set<number>();

  const labels = pivoted.categories.map((c) => (timeAxis ? categoryLabel(c, grain) : dimensionLabel(c, xColumn, dataset)));
  const horizontal = vizType === "bar" && Boolean(display.horizontal);
  const plan = planLabels(labels, ctx.width, horizontal);
  const categoryAxis = {
    type: "category" as const,
    data: labels,
    axisTick: { alignWithLabel: true },
    axisLabel: {
      interval: plan.interval,
      rotate: plan.rotate,
      width: plan.maxWidth,
      overflow: "truncate" as const,
      ellipsis: "…",
      hideOverlap: false,
    },
  };

  const area = vizType === "area";
  const percent = area && display.stack === "percent";
  const stacked = (vizType === "bar" && Boolean(display.stacked)) || (area && (display.stack === "stacked" || percent));
  // Combo: bars or a line per metric, on the left or right axis.
  const combo = vizType === "combo";
  const kinds = ordered.map((sr) =>
    combo ? comboSeries(display, metricName(sr.metric), query.metrics.findIndex((m) => metricName(m) === metricName(sr.metric))) : null,
  );
  const kindOf = (i: number): "bar" | "line" => (vizType === "bar" ? "bar" : (kinds[i]?.type ?? "line"));
  const axisOf = (i: number): 0 | 1 => (kinds[i]?.axis === "right" ? 1 : 0);
  const twoAxes = kinds.some((k) => k?.axis === "right");

  // Say what is measured: an axis showing one metric is titled with its label (several
  // metrics are told apart by the legend instead).
  const valueAxisFor = (side: 0 | 1) => {
    const onSide = combo ? query.metrics.filter((m, mi) => (comboSeries(display, metricName(m), mi).axis === "right" ? 1 : 0) === side) : query.metrics;
    const first = onSide[0];
    const format = percent ? (v: unknown) => `${String(v)}%` : first ? metricFormatter(display, first, dataset) : (v: unknown) => String(v);
    const title = display.axis_titles !== false && onSide.length === 1 && !percent ? metricLabel(onSide[0]!, dataset) : undefined;
    return {
      type: "value" as const,
      ...(percent ? { max: 100 } : {}),
      ...(side === 1 ? { position: "right" as const, splitLine: { show: false } } : {}),
      axisLabel: { formatter: (v: number) => format(v) },
      ...(title === undefined
        ? {}
        : horizontal
          ? { name: title, nameLocation: "middle" as const, nameGap: 28 }
          : { name: title, nameLocation: "end" as const, nameTextStyle: { align: side === 1 ? ("right" as const) : ("left" as const) } }),
    };
  };
  const valueAxis = valueAxisFor(0);
  const axisTitle = "name" in valueAxis ? valueAxis.name : undefined;

  const several = ordered.length > 1;
  const palette = ctx.colors?.filter(Boolean) ?? [];
  const single = !several && display.color ? ctx.colors?.[display.color - 1] : undefined;
  // A series' own color (picked in Customize), else its slot: the color follows the value
  // (one series = clay, the first slot); folded series are the gray "Other".
  const slots = assignSlots(ctx.colorScope, ordered.filter((s) => !s.other).map((s) => s.name), paletteSize(ctx));
  const colorOf = (i: number): string | undefined =>
    single ?? (ordered[i]!.other ? ctx.palette?.other : pickSeriesColor(display, ordered[i]!.name, slots[i] ?? -1, palette, ctx.palette));
  // Conditional colors on single values (not on 100% shares: they'd compare percentages).
  const rules = rulesApply(vizType) && !percent ? colorRules(display) : [];
  const tones = toneColors(ctx);
  const itemOf = (i: number, v: number | null, extra: Record<string, unknown> | null = null) =>
    ruledItem(v, metricName(ordered[i]!.metric), rules, tones, realFormatters[i]!, extra, ctx.labelColor);
  const realFormatters = ordered.map((s) => metricFormatter(display, s.metric, dataset));
  const formatters = percent ? ordered.map(() => (v: unknown) => `${(toNumber(v) ?? 0).toFixed(1)}%`) : realFormatters;
  const names = ordered.map((s) => seriesLabel(s.name, display));
  const shareValues = percent ? shares(ordered.map((s) => s.values)) : null;

  const valueLabel = (i: number) =>
    display.value_labels
      ? {
          show: true,
          position:
            kindOf(i) === "bar" ? (stacked ? ("inside" as const) : horizontal ? ("right" as const) : ("top" as const)) : ("top" as const),
          formatter: (p: { value: unknown }) => formatters[i]!(p.value),
          fontSize: 12,
          ...(ctx.labelColor && !(kindOf(i) === "bar" && stacked) ? { color: ctx.labelColor } : {}),
        }
      : undefined;

  const series: SeriesOption[] = [];
  // The formatter of each pushed series (twins included), by series index.
  const seriesFormatters: ((v: unknown) => string)[] = [];
  const seriesRawFormatters: ((v: unknown) => string)[] = [];
  ordered.forEach((s, i) => {
    const color = colorOf(i);
    const yAxisIndex = twoAxes ? axisOf(i) : undefined;
    if (kindOf(i) === "bar") {
      series.push({
        type: "bar",
        ...(yAxisIndex !== undefined ? { yAxisIndex } : {}),
        name: names[i],
        data: s.values.map((v, ci) =>
          itemOf(
            i,
            v,
            partial.has(ci)
              ? { itemStyle: { opacity: PARTIAL_OPACITY, borderType: "dashed", borderWidth: 1.5, ...(color ? { borderColor: color } : {}) } }
              : null,
          ),
        ) as BarSeriesOption["data"],
        stack: vizType === "bar" && display.stacked ? "total" : undefined,
        barMaxWidth: BAR_MAX_WIDTH,
        emphasis: { focus: "series" },
        label: valueLabel(i),
        ...(color ? { itemStyle: { color } } : {}),
      });
      seriesFormatters.push(formatters[i]!);
      seriesRawFormatters.push(realFormatters[i]!);
      return;
    }
    if (area) {
      // Area: the incomplete periods get a shaded band (markArea below), not a dotted twin:
      // a twin can't be stacked.
      const values = shareValues ? shareValues[i]! : s.values;
      const band = incompleteBand(partial, labels, ctx.tokens?.band, ctx.labelColor);
      series.push({
        type: "line",
        name: names[i],
        data: shareValues ? values.map((v, ci) => ({ value: v, raw: s.values[ci] ?? null })) : (values.map((v) => itemOf(i, v)) as LineSeriesOption["data"]),
        stack: stacked ? "total" : undefined,
        areaStyle: { opacity: stacked ? 0.55 : 0.22 },
        showSymbol: Boolean(display.show_points),
        symbolSize: 6,
        connectNulls: false,
        emphasis: { focus: "series" },
        label: valueLabel(i),
        ...(color ? { itemStyle: { color }, lineStyle: { color, width: 1.5 } } : { lineStyle: { width: 1.5 } }),
        ...(i === 0 && partial.size ? { markArea: band } : {}),
      });
      seriesFormatters.push(formatters[i]!);
      seriesRawFormatters.push(realFormatters[i]!);
      return;
    }
    // Line: incomplete first / last segments are drawn dotted by a twin series (same name, so
    // the legend shows one entry and toggles both).
    const last = s.values.length - 1;
    const solid = s.values.map((v, ci) => ((partial.has(0) && ci === 0) || (partial.has(last) && ci === last) ? null : v));
    series.push({
      type: "line",
      ...(yAxisIndex !== undefined ? { yAxisIndex } : {}),
      name: names[i],
      data: (partial.size && s.values.length > 1 ? solid : s.values).map((v) => itemOf(i, v)) as LineSeriesOption["data"],
      showSymbol: Boolean(display.show_points) || rules.length > 0,
      ...(rules.length && !display.show_points ? { symbolSize: 0.1 } : {}),
      symbolSize: 6,
      connectNulls: false,
      emphasis: { focus: "series" },
      label: valueLabel(i),
      ...(color ? { itemStyle: { color }, lineStyle: { color } } : {}),
    });
    seriesFormatters.push(formatters[i]!);
    seriesRawFormatters.push(realFormatters[i]!);
    if (partial.size && s.values.length > 1) {
      const dotted = s.values.map((v, ci) => {
        const nearFirst = partial.has(0) && ci <= 1;
        const nearLast = partial.has(last) && ci >= last - 1;
        return nearFirst || nearLast ? v : null;
      });
      series.push({
        type: "line",
        ...(yAxisIndex !== undefined ? { yAxisIndex } : {}),
        id: `${PARTIAL_ID}${i}`,
        name: names[i],
        data: dotted,
        showSymbol: Boolean(display.show_points),
        symbolSize: 6,
        connectNulls: false,
        lineStyle: { type: "dotted", width: 2.4, ...(color ? { color } : {}) },
        ...(color ? { itemStyle: { color } } : {}),
        // Labels only at the incomplete points (the solid line has the others).
        label: display.value_labels
          ? { ...valueLabel(i), formatter: (p: { value: unknown; dataIndex: number }) => (partial.has(p.dataIndex) ? formatters[i]!(p.value) : "") }
          : undefined,
        z: 1,
      });
      seriesFormatters.push(formatters[i]!);
      seriesRawFormatters.push(realFormatters[i]!);
    }
  });

  const legendPosition = display.legend ?? "top";
  const showLegend = several && legendPosition !== "none";
  const legend = !showLegend
    ? undefined
    : legendPosition === "right"
      ? { type: "scroll" as const, orient: "vertical" as const, right: 0, top: "middle" as const }
      : legendPosition === "bottom"
        ? { type: "scroll" as const, bottom: 0 }
        : { type: "scroll" as const, top: 0 };

  const option: EChartsOption = {
    grid: {
      ...GRID,
      // Room for the legend and/or the axis title.
      top: showLegend && legendPosition === "top" ? 48 : axisTitle && !horizontal ? 36 : 24,
      bottom: (showLegend && legendPosition === "bottom" ? 36 : GRID.bottom) + (axisTitle && horizontal ? 20 : 0),
      right: showLegend && legendPosition === "right" ? 160 : twoAxes ? 16 : GRID.right,
    },
    legend,
    tooltip: {
      trigger: "axis",
      axisPointer: { type: vizType === "bar" || vizType === "combo" ? "shadow" : "line" },
      // The full category name, even when the axis label is cut.
      formatter: tooltipFormatter(seriesFormatters, partial, labels, percent ? seriesRawFormatters : undefined),
    },
    xAxis: horizontal ? valueAxis : area ? { ...categoryAxis, boundaryGap: false } : categoryAxis,
    yAxis: horizontal ? { ...categoryAxis, inverse: true } : twoAxes ? [valueAxis, valueAxisFor(1)] : valueAxis,
    series,
  };
  return { option, labels: plan, seriesNames: ordered.map((s) => s.name), partial, categories: pivoted.categories };
}

/** Incomplete first / last periods of an area chart: a light band with a dashed edge over the
 * segment that runs into the incomplete point (areas have no gap around points, so a band
 * from a label to itself would have no width). */
function incompleteBand(partial: Set<number>, labels: string[], fill?: string, edge?: string) {
  return {
    silent: true,
    itemStyle: { ...(fill ? { color: fill } : { opacity: 0.08 }), borderType: "dashed" as const, borderWidth: 1, ...(edge ? { borderColor: edge } : {}) },
    label: { show: false },
    data: [...partial].map((ci) => {
      const other = ci === 0 ? Math.min(1, labels.length - 1) : ci - 1;
      return [{ xAxis: labels[Math.min(ci, other)] }, { xAxis: labels[Math.max(ci, other)] }];
    }) as [{ xAxis: string }, { xAxis: string }][],
  };
}

export function cartesianOption(state: ChartState, result: ChartDataResult, dataset: Dataset | null, ctx: DrawContext = {}): EChartsOption {
  return cartesianLayout(state, result, dataset, ctx).option;
}

/** Small trend line under a big number (incomplete first / last periods dotted). */
export function sparklineOption(state: ChartState, trend: ChartDataResult, dataset: Dataset | null, ctx: DrawContext = {}): EChartsOption {
  const metric = state.query.metrics[0]!;
  const grain = state.query.time?.grain ?? null;
  const buckets = trend.rows.map((r) => r[0]);
  const values = trend.rows.map((r) => toNumber(r[1]));
  const labels = buckets.map((b) => categoryLabel(b, grain));
  const partial = incompleteBuckets(buckets, bucketGrain(grain), ctx.coverage ?? {});
  const format = metricFormatter(state.display, metric, dataset);
  const last = values.length - 1;
  const solid = values.map((v, i) => ((partial.has(0) && i === 0) || (partial.has(last) && i === last) ? null : v));
  const dotted = values.map((v, i) => ((partial.has(0) && i <= 1) || (partial.has(last) && i >= last - 1) ? v : null));
  const name = metricLabel(metric, dataset);
  const color = ctx.colors?.[0];
  const series: SeriesOption[] = [
    {
      type: "line",
      name,
      data: partial.size && values.length > 1 ? solid : values,
      showSymbol: false,
      smooth: true,
      lineStyle: { width: 2, ...(color ? { color } : {}) },
      areaStyle: { opacity: 0.12 },
      ...(color ? { itemStyle: { color } } : {}),
    },
  ];
  if (partial.size && values.length > 1) {
    series.push({
      type: "line",
      id: `${PARTIAL_ID}0`,
      name,
      data: dotted,
      showSymbol: false,
      smooth: true,
      lineStyle: { width: 2, type: "dotted", ...(color ? { color } : {}) },
      ...(color ? { itemStyle: { color } } : {}),
    });
  }
  return {
    grid: { left: 4, right: 4, top: 6, bottom: 4 },
    xAxis: { type: "category", data: labels, show: false, boundaryGap: false },
    yAxis: { type: "value", show: false, scale: true },
    tooltip: { trigger: "axis", formatter: tooltipFormatter([format, format], partial, labels) },
    series,
  };
}

/** The original names of a bar / line result's series (what Customize can rename). */
export function seriesNamesOf(state: ChartState, result: ChartDataResult, dataset: Dataset | null): string[] {
  if (state.vizType === "pie") return pieSlices(state, result, dataset).map((s) => s.original);
  if (state.vizType === "treemap" || state.vizType === "funnel") {
    const dim = state.query.dimensions[0] ?? "";
    const di = result.columns.findIndex((c) => c.name === dim);
    const oi = result.columns.findIndex((c) => c.name === OTHER_COLUMN);
    const names = result.rows.map((row) => (oi >= 0 && toNumber(row[oi]) === 1 ? OTHER_LABEL : dimensionLabel(row[di], dim, dataset)));
    return [...new Set(names)];
  }
  if (state.vizType === "scatter") {
    // The "Color by" groups.
    const series = state.query.series;
    const si = series ? result.columns.findIndex((c) => c.name === series) : -1;
    return si < 0 ? [] : [...new Set(result.rows.map((row) => dimensionLabel(row[si], series, dataset)))];
  }
  if (!["bar", "line", "area", "combo"].includes(state.vizType)) return [];
  const xColumn = hasTimeAxis(state) ? state.query.time!.column! : (state.query.dimensions[0] ?? "");
  return pivot(result, xColumn, state.query.series, state.query.metrics, dataset).series.map((s) => s.name);
}

// ---------- pie / donut ----------

/** The result column the backend sets to 1 on the "Other" row (every slice outside the top N). */
export const OTHER_COLUMN = "__other";
export const OTHER_LABEL = "Other";

/** `raw`: the dimension value (undefined for "Other"). */
export type PieSlice = { name: string; original: string; value: number | null; other: boolean; raw?: unknown };

/** Result rows -> slices, labelled (value labels, renames), sorted, "Other" last. */
export function pieSlices(state: ChartState, result: ChartDataResult, dataset: Dataset | null): PieSlice[] {
  const dim = state.query.dimensions[0] ?? "";
  const metric = state.query.metrics[0];
  const index = (name: string) => result.columns.findIndex((c) => c.name === name);
  const di = index(dim);
  const oi = index(OTHER_COLUMN);
  const mi = metric ? index(metricName(metric)) : -1;
  const slices = result.rows.map((row) => {
    const other = oi >= 0 && toNumber(row[oi]) === 1;
    const original = other ? OTHER_LABEL : dimensionLabel(row[di], dim, dataset);
    return { original, name: seriesLabel(original, state.display), value: toNumber(row[mi]), other, ...(other ? {} : { raw: row[di] }) };
  });
  const by = state.display.sort ?? "value";
  const main = slices.filter((s) => !s.other);
  main.sort((a, b) => (by === "value" ? (b.value ?? 0) - (a.value ?? 0) : compareLabels(a.name, b.name)));
  return [...main, ...slices.filter((s) => s.other)];
}

/** Pie or donut. `total`: the metric over everything, shown in the donut's middle. */
/** Theme colors of the rule tones. */
export function toneColors(ctx: DrawContext): ToneColors {
  return { success: ctx.tokens?.success, danger: ctx.tokens?.danger, warning: ctx.tokens?.warning };
}

export function pieOption(
  state: ChartState,
  result: ChartDataResult,
  dataset: Dataset | null,
  ctx: DrawContext & { total?: ChartDataResult | null; centerColor?: string; mutedColor?: string } = {},
): EChartsOption {
  const { display } = state;
  const metric = state.query.metrics[0];
  const format = metric ? metricFormatter(display, metric, dataset) : (v: unknown) => String(v);
  const slices = pieSlices(state, result, dataset);
  const palette = ctx.colors?.filter(Boolean) ?? [];
  // Slices keep their color when others are filtered away (the color follows the value).
  const named = assignSlots(ctx.colorScope, slices.filter((s) => !s.other).map((s) => s.original), paletteSize(ctx));
  let at = 0;
  const sliceSlots = slices.map((s) => (s.other ? -1 : (named[at++] ?? -1)));
  const rules = metric && rulesApply(state.vizType) ? colorRules(display) : [];
  const donut = Boolean(display.donut);
  const legendPosition = display.legend ?? "right";
  const legend =
    legendPosition === "none"
      ? undefined
      : legendPosition === "right"
        ? { type: "scroll" as const, orient: "vertical" as const, right: 0, top: "middle" as const }
        : legendPosition === "bottom"
          ? { type: "scroll" as const, bottom: 0 }
          : { type: "scroll" as const, top: 0 };
  const center: [string, string] = [legendPosition === "right" ? "40%" : "50%", legendPosition === "top" ? "55%" : legendPosition === "bottom" ? "45%" : "50%"];
  const totalValue = ctx.total?.rows[0]?.[0];
  return {
    legend,
    tooltip: {
      trigger: "item",
      formatter: (p: unknown) => {
        const item = p as { name: string; value: unknown; percent: number; marker: string };
        return `${item.marker}${escapeHtml(item.name)}: <b>${escapeHtml(format(item.value))}</b> (${item.percent.toFixed(1)}%)`;
      },
    },
    title:
      donut && ctx.total && totalValue !== undefined
        ? {
            text: format(totalValue),
            subtext: metric ? metricLabel(metric, dataset) : "",
            left: center[0],
            top: center[1],
            textAlign: "center",
            textVerticalAlign: "middle",
            itemGap: 4,
            textStyle: { fontSize: 22, fontWeight: 500, ...(ctx.centerColor ? { color: ctx.centerColor } : {}) },
            subtextStyle: { fontSize: 12, ...(ctx.mutedColor ? { color: ctx.mutedColor } : {}) },
          }
        : undefined,
    series: [
      {
        type: "pie",
        name: metric ? metricLabel(metric, dataset) : "",
        radius: donut ? ["52%", "78%"] : [0, "78%"],
        center,
        avoidLabelOverlap: true,
        itemStyle: { borderColor: "transparent", borderWidth: 2, borderRadius: donut ? 6 : 3 },
        label: display.value_labels
          ? {
              show: true,
              formatter: (params: unknown) => {
                const p = params as { name: string; value: unknown; percent: number };
                return `${p.name}\n${format(p.value)} · ${p.percent.toFixed(0)}%`;
              },
              fontSize: 12,
              ...(ctx.labelColor ? { color: ctx.labelColor } : {}),
            }
          : { show: false },
        labelLine: { show: Boolean(display.value_labels) },
        emphasis: { scaleSize: 6 },
        data: slices.map((s, i) => {
          // "Other" in the quiet stone color; slices in their own color or palette order.
          let color = palette.length ? (s.other ? ctx.palette?.other : pickSeriesColor(display, s.original, sliceSlots[i] ?? -1, palette, ctx.palette)) : undefined;
          const rule = rules.length ? ruleFor(s.value, metricName(metric!), rules) : null;
          if (rule) color = toneColors(ctx)[rule.tone] ?? color;
          return {
            name: s.name,
            value: s.value ?? 0,
            ...(color ? { itemStyle: { color } } : {}),
            // A colored slice always says its value, with ▲ / ▼ (not color alone).
            ...(rule
              ? {
                  label: { show: true, formatter: `${s.name}\n${ruleMarker(rule)} ${format(s.value)}`, fontSize: 12, ...(ctx.labelColor ? { color: ctx.labelColor } : {}) },
                  labelLine: { show: true },
                }
              : {}),
          };
        }),
      },
    ],
  };
}
