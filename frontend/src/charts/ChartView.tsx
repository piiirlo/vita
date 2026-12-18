import type { EChartsOption } from "echarts";
import { ArrowDown, ArrowUp, TriangleAlert } from "lucide-react";
import { colorRules, ruleFor, ruleText } from "./colorRules.ts";
import { lazy, Suspense, useCallback, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import type { ChartDataResult, Dataset } from "../api.ts";
import { CountUp } from "../components/motion.tsx";
import { paperVar as cssVar } from "../lib/cssVar.ts";
import { useTheme } from "../theme/theme.ts";
import { changeRatio, hasTimeAxis, metricFormatter, type Coverage } from "./display.ts";
import { kpiStyle, lollipopBars } from "./kpi.ts";
import EChart, { type EChartClick } from "./EChart.tsx";
import { crossSelection, timeSelection, type OnCrossSelect } from "./crossSelect.ts";
import { usePaletteOverride } from "./PaletteContext.ts";
import { CARTESIAN_VIZ, colorScopeFor, resolveEffective, type EffectivePalette } from "./palette.ts";
import EmptyRange from "./EmptyRange.tsx";
import { hasTimeRange } from "./emptyRange.ts";
import { useTimeExtent } from "./extentCache.ts";
import { categoryLabel, comparedTo, toNumber } from "./format.ts";
import { metricLabel, metricName, PIE_MAX_READABLE, type ChartState } from "./model.ts";
import { funnelOption, gaugeOption, gaugeTargetText, nonAdditive, treemapOption } from "./moreCharts.ts";
import { cartesianLayout, pieOption, pieSlices, sparklineOption, type DrawContext, type DrawToken } from "./options.ts";
import PivotTable from "./PivotTable.tsx";
import TableChart from "./TableChart.tsx";
import { isGrain, splitDim } from "./dimensions.ts";
import { heatmapOption, histogramBins, histogramOption, scatterOption } from "./distribution.ts";
import GrowLoader from "../components/GrowLoader.tsx";

// The world map (and its GeoJSON) load only when a map is drawn.
const WorldMapView = lazy(() => import("./geo/WorldMapView.tsx"));

/** Bar-like charts with a category or time x axis. */
const CARTESIAN = CARTESIAN_VIZ;

/** How long the size must stay still before labels are laid out again. */
const RESIZE_SETTLE_MS = 150;

type Props = {
  state: ChartState;
  result: ChartDataResult;
  trend: ChartDataResult | null;
  /** Big number: the same metric over the period before (for "vs previous period"). */
  previous?: ChartDataResult | null;
  dataset: Dataset | null;
  /** Clears the time range ("Show all time" on an empty result). */
  onShowAllTime?: () => void;
  /** Turns on horizontal bars (offered when many long labels don't fit). */
  onMakeHorizontal?: () => void;
  /** Donut: the metric over everything (center label). */
  total?: ChartDataResult | null;
  /** Editor hints (e.g. "too many slices"); dashboards leave them out. */
  showHints?: boolean;
  /** Cross-filtering (dashboards): a bar, slice, box, country, table row or pivot cell was
   * clicked. Only charts grouped by plain columns offer it. */
  onSelect?: OnCrossSelect;
  /** The saved chart's id: its colors are remembered per chart (colorScopeFor). */
  chartId?: number | null;
};

/** Width of an element (0 until measured, e.g. in tests). Changes are applied once the size
 * settles, so a tile being resized doesn't rebuild its chart on every pointer move (ECharts
 * itself follows the size every frame). */
function useWidth(): [RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const observer = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => setWidth(el.clientWidth), RESIZE_SETTLE_MS);
    });
    observer.observe(el);
    return () => {
      clearTimeout(timer);
      observer.disconnect();
    };
  }, []);
  return [ref, width];
}

/** Real colors for the canvas, re-read when the theme changes. */
function useDrawColors(effective: EffectivePalette | null): Pick<DrawContext, "colors" | "labelColor" | "tokens" | "palette"> {
  const { resolved } = useTheme();
  return useMemo(
    () => {
      // The Vita tokens, or the dashboard's / project's palette (PaletteContext).
      const palette = resolveEffective(effective, resolved, cssVar);
      return {
      palette,
      colors: palette.categorical,
      labelColor: cssVar("--text-muted"),
      tokens: Object.fromEntries(
        (
          [
            ["text", "--text"],
            ["muted", "--text-muted"],
            ["border", "--border-strong"],
            ["band", "--hover"],
            ["danger", "--danger"],
            ["warning", "--warning-text"], // a warning band (status colors are never series)
            ["success", "--success"],
            ["accent", "--accent"],
            ["surface", "--surface"],
            ["sunken", "--surface-sunken"],
            ["tint", "--heat-2"],
            ["data", "--data"],
          ] as [DrawToken, string][]
        ).map(([k, v]) => [k, cssVar(v)]),
      ),
      };
    },
    [resolved, effective],
  );
}

/** Draws a chart from chart-data results. The caller handles loading / error states. */
export default function ChartView({
  state,
  result,
  trend,
  previous = null,
  total = null,
  dataset,
  onShowAllTime,
  onMakeHorizontal,
  showHints = false,
  onSelect,
  chartId = null,
}: Props) {
  const { vizType, query } = state;
  const [boxRef, width] = useWidth();
  const themeColors = useDrawColors(usePaletteOverride());
  // Colors follow values inside one chart's scope (charts/palette.ts colorScopeFor).
  const colorScope = colorScopeFor({
    paletteKey: themeColors.palette?.key,
    chartId,
    datasetId: dataset?.id ?? query.dataset_id,
    vizType,
    series: query.series,
    dimensions: query.dimensions,
  });
  const drawColors = useMemo(() => ({ ...themeColors, colorScope }), [themeColors, colorScope]);
  // Incomplete first / last periods need to know where the data is.
  const timeColumn = query.time?.column ?? null;
  const needsExtent = (CARTESIAN.has(vizType) && hasTimeAxis(state)) || (vizType === "big_number" && trend !== null);
  const extent = useTimeExtent(dataset?.id ?? null, timeColumn, needsExtent && result.rows.length > 0);
  // Heatmaps and pivot tables with date buckets ("order_date@month") mark incomplete periods
  // of the first bucketed column: its data extent, plus the time range when it filters on it.
  const bucketRefs = vizType === "heatmap" || vizType === "pivot_table" ? [...query.dimensions, ...(query.column_dimensions ?? [])] : [];
  const bucketColumn = bucketRefs.map((r) => splitDim(r, dataset)).find((d) => isGrain(d.part))?.column ?? null;
  const bucketExtent = useTimeExtent(dataset?.id ?? null, bucketColumn, bucketColumn !== null && result.rows.length > 0);
  const rangeColumn = timeColumn ?? dataset?.main_time_column ?? null;
  const coverageFor = useCallback(
    (ref: string): Coverage | null => {
      const { column, part } = splitDim(ref, dataset);
      if (!isGrain(part) || column !== bucketColumn || !bucketExtent) return null;
      const filtered = column === rangeColumn;
      return {
        rangeStart: filtered ? result.range_start : null,
        rangeEnd: filtered ? result.range_end : null,
        dataMin: bucketExtent.min,
        dataMax: bucketExtent.max,
      };
    },
    [dataset, bucketColumn, bucketExtent, rangeColumn, result.range_start, result.range_end],
  );
  const coverage: Coverage = useMemo(
    () => ({
      rangeStart: (trend ?? result).range_start,
      rangeEnd: (trend ?? result).range_end,
      dataMin: extent?.min,
      dataMax: extent?.max,
    }),
    [result, trend, extent],
  );

  const layout = useMemo(
    () =>
      CARTESIAN.has(vizType)
        ? cartesianLayout(state, result, dataset, { ...drawColors, width, coverage })
        : null,
    [state, result, dataset, drawColors, width, coverage, vizType],
  );

  // Legend chips: several series and a legend on top; a chip hides / shows one.
  const [hidden, setHidden] = useState<string[]>([]);
  const chips = useMemo(() => (layout && (state.display.legend ?? "top") === "top" ? legendChips(layout.option) : []), [layout, state.display.legend]);
  const chipLegend = chips.length > 1;
  const lollipop = vizType === "bar" && lollipopBars(state.display, chips.length || 1) && !state.display.horizontal;

  let body: ReactNode;
  if (result.rows.length === 0) {
    // No rows (the API also returns none for a total whose time range had no rows, so a real
    // 0 and "no data" never look the same).
    const empty =
      dataset && hasTimeRange(result.range_start, result.range_end) ? (
        <EmptyRange
          datasetId={dataset.id}
          column={timeColumn}
          start={result.range_start}
          end={result.range_end}
          onShowAllTime={onShowAllTime}
        />
      ) : (
        <p className="chart-empty">No data</p>
      );
    body = vizType === "big_number" || vizType === "gauge" ? <EmptyBigNumber state={state} dataset={dataset} message={empty} /> : empty;
  } else if (vizType === "table") {
    body = <TableChart state={state} result={result} dataset={dataset} onSelect={onSelect} />;
  } else if (vizType === "pie") {
    body = <PieView state={state} result={result} total={total} dataset={dataset} drawColors={drawColors} showHints={showHints} onSelect={onSelect} />;
  } else if (vizType === "big_number") {
    body = <BigNumber state={state} result={result} trend={trend} previous={previous} dataset={dataset} coverage={coverage} drawColors={drawColors} />;
  } else if (vizType === "pivot_table") {
    body = <PivotTable state={state} result={result} dataset={dataset} coverageFor={coverageFor} onSelect={onSelect} />;
  } else if (vizType === "heatmap") {
    body = <HeatmapView state={state} result={result} dataset={dataset} drawColors={drawColors} coverageFor={coverageFor} />;
  } else if (vizType === "scatter") {
    body = <ScatterView state={state} result={result} dataset={dataset} drawColors={drawColors} />;
  } else if (vizType === "histogram") {
    body = <HistogramView state={state} result={result} dataset={dataset} drawColors={drawColors} />;
  } else if (vizType === "world_map") {
    body = (
      <Suspense fallback={<GrowLoader place="tile" label="Loading the map" className="map-skeleton" />}>
        <WorldMapView state={state} result={result} dataset={dataset} drawColors={drawColors} showHints={showHints} onSelect={onSelect} />
      </Suspense>
    );
  } else if (vizType === "treemap") {
    body = <TreemapView state={state} result={result} total={total} dataset={dataset} drawColors={drawColors} showHints={showHints} onSelect={onSelect} />;
  } else if (vizType === "funnel") {
    body = <FunnelView state={state} result={result} dataset={dataset} drawColors={drawColors} />;
  } else if (vizType === "gauge") {
    body = <GaugeView state={state} result={result} dataset={dataset} drawColors={drawColors} />;
  } else {
    const plan = layout!.labels;
    // Dates run in order, so skipping some date labels hides nothing; category labels are
    // never skipped or cut without saying so.
    const notice = hasTimeAxis(state)
      ? null
      : plan.crowded
        ? `Not every label fits; hover a ${vizType === "bar" || vizType === "combo" ? "bar" : "point"} for its name.`
        : plan.suggestHorizontal && vizType === "bar"
          ? plan.truncated
            ? "Long labels are cut; hover a bar for its full name. Horizontal bars have room for them."
            : "Many long labels: horizontal bars may be easier to read."
          : null;
    body = (
      <>
        {chipLegend && (
          <div className="chips chart-chips" role="group" aria-label="Series">
            {chips.map((c) => {
              const on = !hidden.includes(c.name);
              return (
                <button
                  key={c.name}
                  type="button"
                  className="chip"
                  aria-pressed={on}
                  onClick={() => setHidden((h) => (on ? (h.length < chips.length - 1 ? [...h, c.name] : h) : h.filter((n) => n !== c.name)))}
                >
                  <i className="catdot" style={{ background: c.color }} aria-hidden />
                  {c.name}
                </button>
              );
            })}
          </div>
        )}
        <EChart
          look={{
            ...(lollipop ? { lollipop: { target: state.display.bar_target ?? null, latest: hasTimeAxis(state) } } : {}),
            ...(chipLegend ? { chipLegend: true, hiddenSeries: hidden } : {}),
          }}
          option={layout!.option}
          onItemClick={
            onSelect
              ? (p) => {
                  const x = layout!.categories[p.dataIndex];
                  const sel = hasTimeAxis(state)
                    ? timeSelection(query.time?.column, x, query.time?.grain)
                    : crossSelection([[query.dimensions[0], x]], dataset);
                  if (sel) onSelect(sel);
                }
              : undefined
          }
          label={`${CHART_NAMES[vizType] ?? "Chart"} of ${query.metrics.map((m) => metricLabel(m, dataset)).join(", ")}${
            layout!.partial.size ? ` (${vizType === "area" ? "shaded" : "dotted or lighter"}: incomplete period)` : ""
          }`}
        />
        {notice && (
          <p className="chart-notice" role="note">
            <TriangleAlert size={14} aria-hidden />
            <span>{notice}</span>
            {vizType === "bar" && onMakeHorizontal && (
              <button type="button" className="small" onClick={onMakeHorizontal}>
                Make horizontal
              </button>
            )}
          </p>
        )}
      </>
    );
  }

  return (
    <div ref={boxRef} className={`chart-view chart-view-${vizType}`}>
      {body}
    </div>
  );
}

function BigNumber({
  state,
  result,
  trend,
  previous,
  dataset,
  coverage,
  drawColors,
}: {
  state: ChartState;
  result: ChartDataResult;
  trend: ChartDataResult | null;
  previous: ChartDataResult | null;
  dataset: Dataset | null;
  coverage: Coverage;
  drawColors: Pick<DrawContext, "colors" | "labelColor" | "palette" | "colorScope">;
}) {
  const { display, query } = state;
  const metric = query.metrics[0];
  const value = result.rows[0]?.[0];
  const format = metric ? metricFormatter(display, metric, dataset) : (v: unknown) => String(v);
  // Conditional color: the rule's tone + an arrow + words (never color alone).
  const rule = metric && toNumber(value) !== null ? ruleFor(value, metricName(metric), colorRules(display)) : null;
  const status = rule ? `is-${rule.when} is-${rule.tone}` : null;
  const grain = query.time?.grain ?? null;
  const trendOption = useMemo(
    () => (trend && trend.rows.length > 1 ? sparklineOption(state, trend, dataset, { ...drawColors, coverage }) : null),
    [state, trend, dataset, drawColors, coverage],
  );

  const style = kpiStyle(display);
  if (style === "classic")
    return (
      <div className={bigNumberClass(display)}>
        <div className={`big-number-value${status ? ` ${status}` : ""}`} data-testid="big-number-value">
          <BigValue value={value} format={format} />
        </div>
        {rule && <RuleStatus rule={rule} status={status!} format={format} />}
        <div className="big-number-subtitle">{display.subtitle || (metric ? metricLabel(metric, dataset) : "")}</div>
        {display.compare_previous && previous && <Comparison value={value} previous={previous} format={format} />}
        {trendOption && (
          <>
            <EChart className="big-number-trend" option={trendOption} label="Trend" look={{ sparkline: true }} />
            {display.trend_dates && trend && (
              <div className="big-number-trend-dates" data-testid="trend-dates">
                <span>{categoryLabel(trend.rows[0]?.[0], grain)}</span>
                <span>{categoryLabel(trend.rows.at(-1)?.[0], grain)}</span>
              </div>
            )}
          </>
        )}
      </div>
    );

  // Vita's KPI card: the value (left-aligned unless a position was picked), then a foot with
  // the delta chip and a quiet line, the sparkline bottom-right; the hero card adds a bar.
  const n = toNumber(value);
  const target = style === "hero" ? (display.kpi_target ?? null) : null;
  const share = target && n !== null && target !== 0 ? n / target : null;
  const subtitle = display.subtitle || (metric ? metricLabel(metric, dataset) : "");
  return (
    <div
      className={`${bigNumberClass(display)} kpi kpi-${style}`}
      data-positioned={display.align || display.valign ? "" : undefined}
    >
      <div className={`big-number-value${status ? ` ${status}` : ""}`} data-testid="big-number-value">
        <BigValue value={value} format={format} />
      </div>
      {rule && <RuleStatus rule={rule} status={status!} format={format} />}
      <div className="kpi-foot">
        {display.compare_previous && previous && <Comparison value={value} previous={previous} format={format} />}
        <span className="big-number-subtitle">
          {share !== null ? `${Math.round(share * 100)}% of ${format(target)}` : subtitle}
        </span>
        {trendOption && style !== "hero" && <EChart className="kpi-spark" option={trendOption} label="Trend" look={{ sparkline: true }} />}
      </div>
      {share !== null && (
        <span className="kpi-bar" role="img" aria-label={`${Math.round(share * 100)}% of the target`}>
          <i style={{ transform: `scaleX(${Math.max(0, Math.min(1, share))})` }} />
        </span>
      )}
      {trendOption && display.trend_dates && trend && style !== "hero" && (
        <div className="big-number-trend-dates" data-testid="trend-dates">
          <span>{categoryLabel(trend.rows[0]?.[0], grain)}</span>
          <span>{categoryLabel(trend.rows.at(-1)?.[0], grain)}</span>
        </div>
      )}
    </div>
  );
}

/** "Below $5,000" with an arrow (conditional colors never rely on color alone). */
function RuleStatus({ rule, status, format }: { rule: NonNullable<ReturnType<typeof ruleFor>>; status: string; format(v: unknown): string }) {
  return (
    <div className={`big-number-status ${status}`} data-testid="big-number-status">
      {rule.when === "below" ? <ArrowDown size={14} aria-hidden /> : <ArrowUp size={14} aria-hidden />}
      {ruleText(rule, format)}
    </div>
  );
}

/** Size and position of a big number in its card (centered by default; the subtitle, the
 * comparison and the trend line follow). */
function bigNumberClass(display: ChartState["display"]): string {
  return `big-number big-number-size-${display.font_size ?? "auto"} big-number-h-${display.align ?? "center"} big-number-v-${display.valign ?? "middle"}`;
}

const CHART_NAMES: Partial<Record<ChartState["vizType"], string>> = { bar: "Bar chart", line: "Line chart", area: "Area chart", combo: "Combo chart" };

type DrawColors = Pick<DrawContext, "colors" | "labelColor" | "tokens" | "palette" | "colorScope">;

function TreemapView({
  state,
  result,
  total,
  dataset,
  drawColors,
  showHints,
  onSelect,
}: {
  state: ChartState;
  result: ChartDataResult;
  total: ChartDataResult | null;
  dataset: Dataset | null;
  drawColors: DrawColors;
  showHints: boolean;
  onSelect?: OnCrossSelect;
}) {
  const option = useMemo(() => {
    const built = treemapOption(state, result, dataset, { ...drawColors, total });
    // Cross-filtering: a click selects the box instead of zooming into it.
    return onSelect && Array.isArray(built.series) ? { ...built, series: built.series.map((s) => ({ ...s, nodeClick: false as const })) } : built;
  }, [state, result, dataset, drawColors, total, onSelect]);
  const onItemClick = onSelect
    ? (p: EChartClick) => {
        const path = (p.data as { rawPath?: unknown[] } | undefined)?.rawPath;
        const sel = path ? crossSelection(path.map((v, i) => [state.query.dimensions[i], v]), dataset) : null;
        if (sel) onSelect(sel);
      }
    : undefined;
  const metric = state.query.metrics[0];
  const hint = showHints && state.query.dimensions.length === 2 && nonAdditive(state, dataset);
  return (
    <>
      <EChart option={option} onItemClick={onItemClick} label={`Treemap of ${metric ? metricLabel(metric, dataset) : ""}`} />
      {hint && (
        <p className="chart-notice" role="note">
          <TriangleAlert size={14} aria-hidden />
          <span>Box sizes add up their parts, which isn't meaningful for this metric. Hover a group for its real value, or use a sum or count.</span>
        </p>
      )}
    </>
  );
}

function HeatmapView({
  state,
  result,
  dataset,
  drawColors,
  coverageFor,
}: {
  state: ChartState;
  result: ChartDataResult;
  dataset: Dataset | null;
  drawColors: DrawColors;
  coverageFor: (ref: string) => Coverage | null;
}) {
  const { option, partial } = useMemo(
    () => heatmapOption(state, result, dataset, { ...drawColors, coverageFor }),
    [state, result, dataset, drawColors, coverageFor],
  );
  const metric = state.query.metrics[0];
  return (
    <EChart
      option={option}
      label={`Heatmap of ${metric ? metricLabel(metric, dataset) : ""}${partial ? " (dashed cells: incomplete period)" : ""}`}
    />
  );
}

function ScatterView({ state, result, dataset, drawColors }: { state: ChartState; result: ChartDataResult; dataset: Dataset | null; drawColors: DrawColors }) {
  const option = useMemo(() => scatterOption(state, result, dataset, drawColors), [state, result, dataset, drawColors]);
  const [x, y] = state.query.metrics;
  return (
    <>
      <EChart option={option} label={`Scatter plot of ${y ? metricLabel(y, dataset) : ""} against ${x ? metricLabel(x, dataset) : ""}`} />
      {result.truncated && (
        <p className="chart-notice" role="note">
          <TriangleAlert size={14} aria-hidden />
          <span>Showing the first {result.rows.length.toLocaleString("en-US")} points: add a filter or raise the row limit to see more.</span>
        </p>
      )}
    </>
  );
}

function HistogramView({ state, result, dataset, drawColors }: { state: ChartState; result: ChartDataResult; dataset: Dataset | null; drawColors: DrawColors }) {
  const option = useMemo(() => histogramOption(state, result, dataset, drawColors), [state, result, dataset, drawColors]);
  const { missing } = useMemo(() => histogramBins(state, result), [state, result]);
  const metric = state.query.metrics[0];
  const format = metric ? metricFormatter(state.display, metric, dataset) : (v: unknown) => String(v);
  return (
    <>
      <EChart option={option} label={`Histogram of ${state.query.bins?.column ?? ""}`} />
      {(missing !== null || result.truncated) && (
        <p className="chart-notice" role="note">
          <TriangleAlert size={14} aria-hidden />
          <span>
            {missing !== null && `Rows without a value aren't in any bin (${format(missing)}). `}
            {result.truncated && "Too many bins for the row limit: widen the bins or raise the limit."}
          </span>
        </p>
      )}
    </>
  );
}

function FunnelView({ state, result, dataset, drawColors }: { state: ChartState; result: ChartDataResult; dataset: Dataset | null; drawColors: DrawColors }) {
  const option = useMemo(() => funnelOption(state, result, dataset, drawColors), [state, result, dataset, drawColors]);
  const metric = state.query.metrics[0];
  return <EChart option={option} label={`Funnel of ${metric ? metricLabel(metric, dataset) : ""}`} />;
}

function GaugeView({ state, result, dataset, drawColors }: { state: ChartState; result: ChartDataResult; dataset: Dataset | null; drawColors: DrawColors }) {
  const option = useMemo(() => gaugeOption(state, result, dataset, drawColors), [state, result, dataset, drawColors]);
  const metric = state.query.metrics[0];
  const value = result.rows[0]?.[0];
  const format = metric ? metricFormatter(state.display, metric, dataset) : (v: unknown) => String(v);
  const target = gaugeTargetText(state, result, dataset);
  const n = toNumber(value);
  const goal = state.display.gauge_target ?? null;
  const max = (option.series as { max?: number }[] | undefined)?.[0]?.max ?? null;
  // Vita's target card: the dial, then the numbers that matter beside it.
  const stats: [string, string][] =
    goal !== null && n !== null
      ? [
          ["Target", format(goal)],
          ["Reached", goal ? `${Math.round((n / goal) * 100)}%` : "-"],
          [n >= goal ? "Above target by" : "Still to go", format(Math.abs(goal - n))],
        ]
      : [
          ["Value", format(value)],
          ...(max !== null ? ([["Out of", format(max)]] as [string, string][]) : []),
        ];
  return (
    <div className="gauge gauge-dial">
      <div className="gauge-ring">
        <EChart option={option} look={{ dial: true }} label={`Gauge: ${metric ? metricLabel(metric, dataset) : ""} ${format(value)}${target ? `, ${target}` : ""}`} />
      </div>
      <dl className="gauge-stats">
        {stats.map(([dt, dd]) => (
          <div key={dt}>
            <dt>{dt}</dt>
            <dd>{dd}</dd>
          </div>
        ))}
      </dl>
      {target && (
        <p className="sr-only" data-testid="gauge-target">
          {target}
        </p>
      )}
    </div>
  );
}

/** The series a legend would list (name and color), for the legend chips. */
function legendChips(option: EChartsOption): { name: string; color: string }[] {
  const series = (Array.isArray(option.series) ? option.series : option.series ? [option.series] : []) as {
    name?: string;
    id?: string;
    itemStyle?: { color?: unknown };
    lineStyle?: { color?: unknown };
  }[];
  const seen = new Map<string, string>();
  for (const s of series) {
    if (!s.name || String(s.id ?? "").startsWith("partial:") || seen.has(s.name)) continue;
    const color = s.itemStyle?.color ?? s.lineStyle?.color;
    seen.set(s.name, typeof color === "string" ? color : "currentColor");
  }
  return [...seen].map(([name, color]) => ({ name, color }));
}

/** A big number with no data: "-" instead of a number (never 0), then why. */
function EmptyBigNumber({ state, dataset, message }: { state: ChartState; dataset: Dataset | null; message: ReactNode }) {
  const metric = state.query.metrics[0];
  return (
    <div className={`${bigNumberClass(state.display)} big-number-empty${kpiStyle(state.display) === "classic" ? "" : ` kpi kpi-${kpiStyle(state.display)}`}`}>
      <div className="big-number-value is-empty" data-testid="big-number-value" aria-label="No data">
        -
      </div>
      <div className="big-number-subtitle">{state.display.subtitle || (metric ? metricLabel(metric, dataset) : "")}</div>
      {message}
    </div>
  );
}

/** "▲ +12.3% vs Nov 2026" (arrow and sign, so it isn't color alone). */
function Comparison({ value, previous, format }: { value: unknown; previous: ChartDataResult; format(v: unknown): string }) {
  const before = previous.rows[0]?.[0];
  const change = changeRatio(value, before);
  const period = comparedTo(previous.range_start, previous.range_end);
  if (change === null) {
    return (
      <div className="big-number-change" data-testid="big-number-change" title={`Previous period: ${period}`}>
        No data to compare with ({period})
      </div>
    );
  }
  const direction = change > 0 ? "up" : change < 0 ? "down" : "flat";
  const pct = `${change > 0 ? "+" : change < 0 ? "−" : "±"}${Math.abs(change * 100).toFixed(1)}%`;
  return (
    <div
      className={`big-number-change is-${direction}`}
      data-testid="big-number-change"
      title={`Previous period (${period}): ${format(before)}`}
    >
      {direction === "up" ? <ArrowUp size={14} aria-hidden /> : direction === "down" ? <ArrowDown size={14} aria-hidden /> : null}
      <strong>{pct}</strong>
      <span className="big-number-change-label">
        vs {period} ({format(before)})
      </span>
    </div>
  );
}

/** "$319,470.51" with the decimals in the accent color (like the mockup). */
function splitDecimals(text: string) {
  const m = /^(.*\d)(\.\d+)(\D*)$/.exec(text);
  if (!m) return text;
  return (
    <>
      {m[1]}
      <span className="big-number-frac">{m[2]}</span>
      {m[3]}
    </>
  );
}

/** The big number counts up from 0 the first time it is shown. */
function BigValue({ value, format }: { value: unknown; format(v: unknown): string }) {
  const n = toNumber(value);
  if (n === null) return <>{format(value)}</>;
  return <CountUp value={n} format={(x) => format(x)} render={splitDecimals} />;
}

function PieView({
  state,
  result,
  total,
  dataset,
  drawColors,
  showHints,
  onSelect,
}: {
  state: ChartState;
  result: ChartDataResult;
  total: ChartDataResult | null;
  dataset: Dataset | null;
  drawColors: Pick<DrawContext, "colors" | "labelColor" | "palette" | "colorScope">;
  showHints: boolean;
  onSelect?: OnCrossSelect;
}) {
  const { resolved } = useTheme();
  const onItemClick = onSelect
    ? (p: EChartClick) => {
        const slice = pieSlices(state, result, dataset)[p.dataIndex];
        const sel = slice && !slice.other ? crossSelection([[state.query.dimensions[0], slice.raw]], dataset) : null;
        if (sel) onSelect(sel);
      }
    : undefined;
  const option = useMemo(
    () =>
      pieOption(state, result, dataset, {
        ...drawColors,
        total,
        centerColor: cssVar("--text"),
        mutedColor: cssVar("--text-muted"),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the center colors follow the theme
    [state, result, dataset, drawColors, total, resolved],
  );
  const slices = result.rows.length;
  const metric = state.query.metrics[0];
  return (
    <>
      <EChart option={option} onItemClick={onItemClick} label={`${state.display.donut ? "Donut" : "Pie"} chart of ${metric ? metricLabel(metric, dataset) : ""}`} />
      {showHints && slices > PIE_MAX_READABLE && (
        <p className="chart-notice" role="note" data-testid="pie-warning">
          <TriangleAlert size={14} aria-hidden />
          <span>
            {slices} slices: a pie is hard to read past {PIE_MAX_READABLE}. Lower “Top slices” to group the rest into “Other”, or use
            a bar chart.
          </span>
        </p>
      )}
    </>
  );
}
