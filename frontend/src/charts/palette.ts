/**
 * Chart palettes (Part 20). The built-in Vita palette is design tokens; client palettes
 * (Round 2) come from the API as plain colors (`resolveEffective`).
 *
 * Rules:
 * - Categorical: 8 colors in a fixed order (--series-1..8; clay first). One series is clay.
 * - Color follows the value, not its rank: a value keeps the color it got the first time it
 *   was drawn in the same scope (a dataset + the column or metrics that make the series), so
 *   filtering never repaints the rest. First sight assigns in rank order (the palette order).
 * - Over 8 series the smallest fold into a gray "Other" (--series-other).
 * - Sequential: a clay ramp, light to dark (--seq-1..5). Diverging: ink blue / gray / clay
 *   (--div-neg / --div-mid / --div-pos), never red / green.
 * - Status colors (success / warning / danger) are never series.
 * Client palettes (Round 2): 2-12 colors per theme. With fewer colors than series they are
 * filled with tints and shades of their own colors (never new hues), then "Other" in gray.
 * Fixed value colors ("Casablanca" = #1f4e9c, case-insensitive) beat every slot.
 */
import { darkVersion, fromLch, lch, mix } from "../palettes/color.ts";

export type PaletteTokens = {
  categorical: string[];
  other: string;
  sequential: string[];
  diverging: [string, string, string];
};

export const PALETTES: Record<string, PaletteTokens> = {
  vita: {
    categorical: Array.from({ length: 8 }, (_, i) => `--series-${i + 1}`),
    other: "--series-other",
    sequential: ["--seq-1", "--seq-2", "--seq-3", "--seq-4", "--seq-5"],
    diverging: ["--div-neg", "--div-mid", "--div-pos"],
  },
};

export const DEFAULT_PALETTE = "vita";
/** How many series get their own color; the rest fold into "Other". */
export const CATEGORICAL_MAX = 8;
export const OTHER_SERIES = "Other";

export type ResolvedPalette = {
  categorical: string[];
  other: string;
  sequential: string[];
  diverging: [string, string, string];
  /** Fixed colors by value, keys lowercased (the current theme's colors). */
  values?: Record<string, string>;
  /** Which palette (for the color memory's scope). */
  key?: string;
};

/** The colors a dashboard / project draws with (the API's EffectivePalette). */
export type EffectivePalette = {
  source: "vita" | "project" | "dashboard";
  palette_id: number | null;
  name: string;
  /** Empty = the built-in Vita palette (the theme's tokens). */
  colors: string[];
  dark_colors: string[];
  value_colors: Record<string, string>;
};

export const CLIENT_MAX = 12;

/** A client palette's colors filled up to 3 per color (at most 12): the colors, then a
 * shade and a tint of each (in dark mode the tint first: shades fade on dark cards). */
export function expandColors(colors: string[], theme: "light" | "dark"): string[] {
  if (colors.length >= CLIENT_MAX) return colors.slice(0, CLIENT_MAX);
  // In LCh, so the hue stays the color's own: a shade is darker, a tint lighter and softer.
  const shade = colors.map((c) => {
    const [L, C, h] = lch(c);
    return fromLch(Math.max(12, L - (theme === "dark" ? 14 : 16)), C, h);
  });
  const tint = colors.map((c) => {
    const [L, C, h] = lch(c);
    return fromLch(Math.min(92, L + (theme === "dark" ? 14 : 18)), C * 0.8, h);
  });
  const variants = theme === "dark" ? [tint, shade] : [shade, tint];
  return [...colors, ...variants.flat()].slice(0, Math.min(CLIENT_MAX, colors.length * 3));
}

function valuesFor(values: Record<string, string>, theme: "light" | "dark"): Record<string, string> {
  return Object.fromEntries(Object.entries(values).map(([k, c]) => [k.trim().toLowerCase(), theme === "dark" ? darkVersion(c) : c]));
}

/** What charts draw with: the Vita tokens (plus fixed value colors) or a client palette. */
export function resolveEffective(
  effective: EffectivePalette | null | undefined,
  theme: "light" | "dark",
  read: (token: string) => string,
): ResolvedPalette {
  const vita = resolvePalette(read);
  if (!effective) return vita;
  const values = valuesFor(effective.value_colors, theme);
  if (!effective.colors.length) return { ...vita, values };
  const own = theme === "dark" && effective.dark_colors.length === effective.colors.length ? effective.dark_colors : effective.colors;
  const first = own[0]!;
  const card = read("--surface") || (theme === "dark" ? "#2f3135" : "#f7f6f4");
  const toward = theme === "dark" ? "#ffffff" : "#000000";
  return {
    categorical: expandColors(own, theme),
    other: vita.other,
    // Sequential: the first color's own ramp, from near the card to deeper than the color.
    sequential: [mix(first, card, 0.75), mix(first, card, 0.45), first, mix(first, toward, 0.2), mix(first, toward, 0.38)],
    // Diverging: the second color / gray / the first (the brand's own pair, never red / green).
    diverging: [own[1] ?? vita.diverging[0], vita.diverging[1], first],
    values,
    key: `p${effective.palette_id ?? "x"}`,
  };
}

/** A fixed color for a value (case-insensitive), if the palette has one. */
export function fixedColor(palette: ResolvedPalette | undefined, name: string): string | undefined {
  return palette?.values?.[name.trim().toLowerCase()];
}

/** The palette's real colors (canvas can't read CSS variables). */
export function resolvePalette(read: (token: string) => string, name = DEFAULT_PALETTE): ResolvedPalette {
  const p = PALETTES[name] ?? PALETTES[DEFAULT_PALETTE]!;
  return {
    categorical: p.categorical.map(read),
    other: read(p.other),
    sequential: p.sequential.map(read),
    diverging: [read(p.diverging[0]), read(p.diverging[1]), read(p.diverging[2])],
  };
}

// ---------- color follows the value ----------

/** Chart types whose series are its metrics unless a series column is set. */
export const CARTESIAN_VIZ = new Set(["bar", "line", "area", "combo"]);

/**
 * The scope a chart's colors are remembered in: the palette, the chart itself (its id, or
 * "new" + its dataset while unsaved) and what makes its series. One scope per chart, so the
 * colors depend only on the chart and its own results, never on which other chart was drawn
 * first: a dashboard tile, a share link, the editor and a report image of the same chart get
 * the same colors. (A dataset-wide scope let the first chart drawn claim the first color.)
 */
export function colorScopeFor(input: {
  paletteKey: string | undefined;
  chartId: number | null | undefined;
  datasetId: number;
  vizType: string;
  series: string | null | undefined;
  dimensions: string[];
}): string {
  const chart = input.chartId != null ? `chart:${input.chartId}` : `new:${input.datasetId}`;
  const by = input.series ?? (CARTESIAN_VIZ.has(input.vizType) ? "metrics" : (input.dimensions[0] ?? "metrics"));
  return `${input.paletteKey ?? "vita"}|${chart}|${by}`;
}

/** scope -> value -> palette slot. Lives for the page session (filters, refreshes, tiles that
 * remount): enough for "filtering never repaints the rest". */
const memory = new Map<string, Map<string, number>>();

/**
 * Palette slots (0..size-1) for series names in rank order; -1 = beyond `size` (gray "Other").
 * Without a scope, slots follow rank. With one, a value seen before keeps its slot; a new
 * value takes the first slot nobody in this scope has, else the first slot free in this draw.
 */
export function assignSlots(scope: string | undefined, names: string[], size = CATEGORICAL_MAX): number[] {
  if (!scope) return names.map((_, i) => (i < size ? i : -1));
  let known = memory.get(scope);
  if (!known) {
    known = new Map();
    memory.set(scope, known);
  }
  const used = new Set<number>();
  const slots = names.map((name) => {
    const slot = known.get(name);
    if (slot === undefined || used.has(slot)) return null;
    used.add(slot);
    return slot;
  });
  const taken = new Set(known.values());
  return slots.map((slot, i) => {
    if (slot !== null) return slot;
    if (i >= size) return -1;
    const name = names[i]!;
    for (let s = 0; s < size; s++) {
      if (!taken.has(s) && !used.has(s)) {
        known.set(name, s);
        taken.add(s);
        used.add(s);
        return s;
      }
    }
    // Every slot is remembered for other values: borrow one free in this draw (not stored).
    for (let s = 0; s < size; s++) {
      if (!used.has(s)) {
        used.add(s);
        return s;
      }
    }
    return -1;
  });
}

/** Tests only: forget every remembered color. */
export function resetColorMemory(): void {
  memory.clear();
}

// ---------- over 8 series ----------

export type FoldableSeries = { name: string; values: (number | null)[] };

/**
 * Keeps the `max` series with the largest totals (in their order) and folds the rest into one
 * "Other" series: summed when the metric adds up (sum / count), else drawn in gray one by one
 * (an average of averages would be wrong). `other` marks what is drawn in the gray.
 */
export function foldSeries<T extends FoldableSeries>(
  series: T[],
  additive: boolean,
  max = CATEGORICAL_MAX,
): { series: (T & { other?: boolean })[]; folded: number } {
  if (series.length <= max) return { series, folded: 0 };
  const total = (s: T) => s.values.reduce<number>((sum, v) => sum + (v === null ? 0 : Math.abs(v)), 0);
  const keep = new Set([...series].sort((a, b) => total(b) - total(a)).slice(0, max));
  const kept = series.filter((s) => keep.has(s));
  const rest = series.filter((s) => !keep.has(s));
  if (!additive) return { series: [...kept, ...rest.map((s) => ({ ...s, other: true }))], folded: rest.length };
  const length = Math.max(...series.map((s) => s.values.length));
  const values = Array.from({ length }, (_, i) => {
    const parts = rest.map((s) => s.values[i] ?? null).filter((v): v is number => v !== null);
    return parts.length ? parts.reduce((a, b) => a + b, 0) : null;
  });
  const other = { ...rest[0]!, name: OTHER_SERIES, values, other: true };
  return { series: [...kept, other], folded: rest.length };
}
