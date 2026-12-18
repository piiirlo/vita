import { createContext, useContext } from "react";
import type { EffectivePalette } from "./palette.ts";

/** The colors the charts below are drawn with (Part 20 round 2): a dashboard's or a project's
 * palette from the API. null = the built-in Vita palette. Provided by the dashboard page (share
 * links too), the chart editor and the report render page. */
export const PaletteContext = createContext<EffectivePalette | null>(null);

export function usePaletteOverride(): EffectivePalette | null {
  return useContext(PaletteContext);
}
