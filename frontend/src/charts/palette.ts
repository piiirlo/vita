/**
 * The Vita palette (Part 20). Chart colors are named palettes of design tokens, so Round 2
 * can register more; "vita" is the only one for now.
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
 */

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
};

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
