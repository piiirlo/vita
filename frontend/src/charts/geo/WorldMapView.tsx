/** The world map, lazy-loaded with its GeoJSON (only charts that are maps load either). */
import { TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { ChartDataResult, Dataset } from "../../api.ts";
import EChart from "../EChart.tsx";
import { metricLabel, type ChartState } from "../model.ts";
import type { DrawContext } from "../options.ts";
import { loadWorld } from "./loadWorld.ts";
import { countryRawValues, unmatchedNotice, worldMapOption, worldMatch } from "./worldMap.ts";
import { countrySelection, type OnCrossSelect } from "../crossSelect.ts";
import GrowLoader from "../../components/GrowLoader.tsx";

export default function WorldMapView({
  state,
  result,
  dataset,
  drawColors,
  showHints,
  onSelect,
}: {
  state: ChartState;
  result: ChartDataResult;
  dataset: Dataset | null;
  drawColors: Pick<DrawContext, "colors" | "labelColor" | "tokens">;
  showHints: boolean;
  onSelect?: OnCrossSelect;
}) {
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    loadWorld()
      .then(() => !cancelled && setReady(true))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, []);
  const match = useMemo(() => worldMatch(state, result, dataset), [state, result, dataset]);
  const option = useMemo(() => worldMapOption(state, match, dataset, drawColors), [state, match, dataset, drawColors]);
  const raws = useMemo(() => (onSelect ? countryRawValues(state, result, dataset) : null), [onSelect, state, result, dataset]);
  const onItemClick =
    onSelect && raws
      ? (p: { name?: string }) => {
          const sel = countrySelection(state.query.dimensions[0], raws.get(p.name ?? "") ?? [], dataset);
          if (sel) onSelect(sel);
        }
      : undefined;
  const notice = showHints ? unmatchedNotice(match.unmatched) : null;
  const metric = state.query.metrics[0];

  if (failed) {
    return (
      <p className="alert alert-error" role="alert">
        <strong>Error:</strong> the world map couldn't be loaded.
      </p>
    );
  }
  return (
    <>
      {ready ? (
        <EChart option={option} onItemClick={onItemClick} label={`World map of ${metric ? metricLabel(metric, dataset) : ""}: ${match.values.size} countries`} />
      ) : (
        <GrowLoader place="tile" label="Loading the map" className="map-skeleton" />
      )}
      {notice && (
        <p className="chart-notice" role="note" data-testid="map-unmatched">
          <TriangleAlert size={14} aria-hidden />
          <span>
            {notice} Give them value labels with the country's name on the dataset's column.
          </span>
        </p>
      )}
    </>
  );
}
