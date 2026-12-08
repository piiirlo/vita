/** The world map's shapes: loaded (their own chunk) and registered with ECharts once per page.
 * Its own module so tests can load them up front (Part 17) instead of racing the import. */
import { MapChart } from "echarts/charts";
import * as echarts from "echarts/core";
import { WORLD_MAP } from "./worldMap.ts";

echarts.use([MapChart]);

let registered: Promise<void> | null = null;

export function loadWorld(): Promise<void> {
  registered ??= import("./world.json").then((m) => {
    echarts.registerMap(WORLD_MAP, m.default as unknown as Parameters<typeof echarts.registerMap>[1]);
  });
  return registered;
}
