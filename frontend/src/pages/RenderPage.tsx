import { useEffect, useMemo, useState } from "react";
import { useParams } from "react-router";
import { closeShared, errorText, openRender, type DashboardTile, type RenderBundle } from "../api.ts";
import ChartView from "../charts/ChartView.tsx";
import { PaletteContext } from "../charts/PaletteContext.ts";
import { DatasetCache, loadTileData, type DashboardFilters, type TileData } from "../dashboards/tileData.ts";
import { GRID_COLUMNS, GRID_MARGIN, ROW_HEIGHT, tileHeight } from "../dashboards/layout.ts";
import { renderMarkdown } from "../dashboards/markdown.ts";

/** Image boxes (CSS px; the browser takes them at 2x). Keep in step with backend
 * app/schedules/render.py IMAGE_WIDTH / IMAGE_HEIGHT and PDF_WIDTH. */
const IMAGE_WIDTH = 600;
const IMAGE_HEIGHT = 320;
const PDF_WIDTH = 1280;
const PDF_PADDING = 24;

type State = { status: "loading" } | { status: "open"; bundle: RenderBundle } | { status: "error"; message: string };

/**
 * The scheduler's chart pictures (/render/:token, Part 19 round 2). Only the scheduler's
 * headless browser opens this page: the token works once, and its /internal/render calls need
 * a key the browser adds on the way. Always the light theme. Says when it is done for the
 * screenshots: `data-render-open` ("ok" or why not), each chart's `data-render-state`
 * (ready / error, with `data-render-error`) and, for a PDF, `data-render-done`.
 */
export default function RenderPage() {
  const token = useParams().token ?? "";
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", "light");
    let cancelled = false;
    openRender(token)
      .then((bundle) => !cancelled && setState({ status: "open", bundle }))
      .catch((err: unknown) => !cancelled && setState({ status: "error", message: errorText(err) }));
    return () => {
      cancelled = true;
      closeShared();
    };
  }, [token]);

  if (state.status === "loading") return <div className="render-page" aria-busy="true" />;
  if (state.status === "error") {
    return (
      <div className="render-page" data-render-open={state.message || "The page couldn't open."}>
        <p>{state.message}</p>
      </div>
    );
  }
  const { bundle } = state;
  return (
    <PaletteContext.Provider value={bundle.palette ?? null}>
      <div className="render-page" data-render-open="ok">
        {bundle.mode === "pdf" ? <PdfLayout bundle={bundle} /> : <ImageList bundle={bundle} />}
      </div>
    </PaletteContext.Provider>
  );
}

function useRenderContext(bundle: RenderBundle) {
  const datasets = useMemo(() => new DatasetCache(), []);
  // The dashboard's filters at their defaults (what it opens with), like the CSV files.
  const filters = useMemo<DashboardFilters>(() => ({ defs: bundle.dashboard?.filters ?? [], values: {} }), [bundle]);
  return { datasets, filters, dashboardId: bundle.dashboard?.id ?? 0 };
}

function ImageList({ bundle }: { bundle: RenderBundle }) {
  const ctx = useRenderContext(bundle);
  return (
    <div className="render-images">
      {bundle.chart_ids.map((id) => (
        // No title in the picture: the email shows it above.
        <RenderChart key={id} chartId={id} {...ctx} width={IMAGE_WIDTH} height={IMAGE_HEIGHT} bare />
      ))}
    </div>
  );
}

/** The dashboard as laid out (24 columns, 14px rows), for the PDF. */
function PdfLayout({ bundle }: { bundle: RenderBundle }) {
  const ctx = useRenderContext(bundle);
  const [settled, setSettled] = useState<Set<number>>(() => new Set());
  const tiles: DashboardTile[] = bundle.dashboard
    ? bundle.dashboard.layout
    : bundle.chart_ids.map((id, i) => ({ id: `c${id}`, type: "chart", chart_id: id, x: 0, y: i * 24, w: GRID_COLUMNS, h: 22 }));
  const inner = PDF_WIDTH - 2 * PDF_PADDING;
  const column = (inner - (GRID_COLUMNS - 1) * GRID_MARGIN) / GRID_COLUMNS;
  const left = (x: number) => x * (column + GRID_MARGIN);
  const top = (y: number) => y * (ROW_HEIGHT + GRID_MARGIN);
  const height = Math.max(0, ...tiles.map((t) => top(t.y) + tileHeight(t.h)));
  const charts = tiles.filter((t) => t.type === "chart");
  const done = charts.every((t) => settled.has(t.chart_id));
  const settle = (id: number) => setSettled((s) => (s.has(id) ? s : new Set(s).add(id)));

  return (
    <div className="render-pdf" style={{ width: PDF_WIDTH, padding: PDF_PADDING }} data-render-done={done ? "" : undefined}>
      {bundle.dashboard && <h1 className="render-pdf-title">{bundle.dashboard.name}</h1>}
      <div className="render-pdf-grid" style={{ height }}>
        {tiles.map((t) => {
          const style = { left: left(t.x), top: top(t.y), width: t.w * column + (t.w - 1) * GRID_MARGIN, height: tileHeight(t.h) };
          return t.type === "chart" ? (
            <RenderChart key={t.id} chartId={t.chart_id} {...ctx} {...style} onSettled={settle} />
          ) : (
            // Sanitized markdown (marked + DOMPurify), as on the dashboard.
            <div key={t.id} className="render-text card" style={style} dangerouslySetInnerHTML={{ __html: renderMarkdown(t.text) }} />
          );
        })}
      </div>
    </div>
  );
}

type ChartProps = {
  chartId: number;
  datasets: DatasetCache;
  filters: DashboardFilters;
  dashboardId: number;
  width: number;
  height: number;
  left?: number;
  top?: number;
  onSettled?(chartId: number): void;
  /** An email picture: no title, no card around it (the email's card is). */
  bare?: boolean;
};

/** One chart, fresh data, drawn without animation; says when it's on screen. */
function RenderChart({ chartId, datasets, filters, dashboardId, width, height, left, top, onSettled, bare = false }: ChartProps) {
  const [data, setData] = useState<TileData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    loadTileData(chartId, datasets, controller.signal, { cacheTtl: 0, tile: { chartId, dashboardId } }, filters).then(
      (loaded) => !cancelled && setData(loaded),
      (err: unknown) => !cancelled && setError(errorText(err) || "The chart couldn't load."),
    );
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [chartId, datasets, filters, dashboardId]);

  // Two frames for ECharts to paint (no animation: reduced motion), then a short settle.
  useEffect(() => {
    if (!data) return;
    let timer = 0;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        timer = window.setTimeout(() => setReady(true), 300);
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, [data]);

  useEffect(() => {
    if (ready || error) onSettled?.(chartId);
  }, [ready, error, chartId, onSettled]);

  const title = data?.state.display.title?.trim() || data?.chart.name || "";
  const placed = left !== undefined && top !== undefined;
  return (
    <div
      className={`render-chart paper${bare ? " bare" : " card"}${placed ? " placed" : ""}`}
      style={{ width, height, ...(placed ? { left, top } : {}) }}
      data-chart-id={chartId}
      data-render-state={error ? "error" : ready ? "ready" : undefined}
      data-render-error={error ?? undefined}
    >
      {title && !bare && <div className="render-chart-title">{title}</div>}
      <div className="render-chart-body">
        {error ? (
          <p className="text-danger">
            <strong>Error: </strong>
            {error}
          </p>
        ) : (
          data && (
            <ChartView
              state={data.state}
              result={data.main}
              trend={data.trend}
              previous={data.previous}
              total={data.total}
              dataset={data.dataset}
              chartId={chartId}
            />
          )
        )}
      </div>
    </div>
  );
}
