import { useEffect, useState } from "react";
import { getDashboard } from "../api/dashboards.ts";
import { getProjectPalette } from "../api/palettes.ts";
import type { EffectivePalette } from "../charts/palette.ts";

/** The chart editor's preview colors (Part 20 round 2): the dashboard's palette when the
 * editor was opened from one (?dashboard= / ?target=), else the chart's project's palette.
 * null (Vita) while loading or when it can't be read. */
export function useEditorPalette(projectId: number | null | undefined, dashboardId: number | null): EffectivePalette | null {
  const [palette, setPalette] = useState<EffectivePalette | null>(null);
  useEffect(() => {
    let live = true;
    const load = dashboardId
      ? getDashboard(dashboardId).then((d) => d.palette ?? null)
      : projectId
        ? getProjectPalette(projectId)
        : Promise.resolve(null);
    load.then(
      (p) => live && setPalette(p),
      () => live && setPalette(null),
    );
    return () => {
      live = false;
    };
  }, [projectId, dashboardId]);
  return palette;
}
