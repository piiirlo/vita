/** Cross-filtering (Part 15): what clicking a chart element selects. Pure. */
import type { AxisGrain, Dataset, FilterScalar } from "../api.ts";
import { isGrain, splitDim } from "./dimensions.ts";

/** A time period clicked on a time axis (Part 17): days inclusive, and the grain it was a
 * bucket of (for its label). */
export type CrossPeriod = { start: string; end: string; grain: AxisGrain };
/** One column = one of these values; or, with `period`, the column within that period
 * (`values` is then empty). */
export type CrossCondition = { column: string; values: FilterScalar[]; period?: CrossPeriod };
/** What a click selects: a condition per dimension of the element (a pivot cell: its row and
 * column values). */
export type CrossSelection = CrossCondition[];
export type OnCrossSelect = (selection: CrossSelection) => void;

function scalar(value: unknown): FilterScalar | undefined {
  if (value === null || value === undefined) return null;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return value;
  return undefined;
}

/** The last day of the bucket starting on `start` (weeks start on Monday, like the backend). */
function bucketLastDay(start: string, grain: AxisGrain): string {
  const [y, m, d] = start.split("-").map(Number) as [number, number, number];
  const iso = (dt: Date) => dt.toISOString().slice(0, 10);
  switch (grain) {
    case "raw":
    case "day":
      return start;
    case "week":
      return iso(new Date(Date.UTC(y, m - 1, d + 6)));
    case "month":
      return iso(new Date(Date.UTC(y, m, 0)));
    case "quarter":
      return iso(new Date(Date.UTC(y, m + 2, 0)));
    case "year":
      return `${y}-12-31`;
  }
}

/** A time bucket (or a raw time value) as a period of days: "2025-03-01" by month = March. */
export function periodCondition(column: string, raw: unknown, grain: AxisGrain): CrossCondition | null {
  if (typeof raw !== "string" || !/^\d{4}-\d{2}-\d{2}/.test(raw)) return null;
  const start = raw.slice(0, 10);
  return { column, values: [], period: { start, end: bucketLastDay(start, grain), grain } };
}

/** A click on a time axis (x = time buckets of `column`): that period. */
export function timeSelection(column: string | null | undefined, raw: unknown, grain: AxisGrain | null | undefined): CrossSelection | null {
  if (!column || !grain) return null;
  const cond = periodCondition(column, raw, grain);
  return cond ? [cond] : null;
}

/** (dimension ref, raw value) pairs -> a selection. Plain columns filter on their value, date
 * buckets ("order_date@month") on their period; time parts ("@day_of_week") are left out.
 * Null: nothing to filter on. */
export function crossSelection(pairs: [string | undefined, unknown][], dataset: Dataset | null): CrossSelection | null {
  const out: CrossSelection = [];
  for (const [ref, raw] of pairs) {
    if (!ref) continue;
    const { column, part } = splitDim(ref, dataset);
    if (part) {
      const cond = isGrain(part) ? periodCondition(column, raw, part) : null;
      if (cond) out.push(cond);
      continue;
    }
    const value = scalar(raw);
    if (value === undefined) continue;
    out.push({ column: ref, values: [value] });
  }
  return out.length ? out : null;
}

/** A world-map country: every raw value that matched it. */
export function countrySelection(ref: string | undefined, raws: unknown[], dataset: Dataset | null): CrossSelection | null {
  if (!ref || splitDim(ref, dataset).part || raws.length === 0) return null;
  const values = raws.map(scalar).filter((v): v is FilterScalar => v !== undefined);
  return values.length ? [{ column: ref, values }] : null;
}

const norm = (sel: CrossSelection) =>
  JSON.stringify(
    [...sel]
      .map((c) => [c.column, [...c.values].map((v) => JSON.stringify(v)).sort(), c.period ? [c.period.start, c.period.end] : null])
      .sort(),
  );

export function sameSelection(a: CrossSelection | null | undefined, b: CrossSelection | null | undefined): boolean {
  return !!a && !!b && norm(a) === norm(b);
}
