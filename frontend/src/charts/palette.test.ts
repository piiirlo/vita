import { afterEach, describe, expect, it } from "vitest";
import { comparedTo } from "./format.ts";
import { CATEGORICAL_MAX, OTHER_SERIES, PALETTES, assignSlots, foldSeries, resetColorMemory, resolvePalette } from "./palette.ts";

afterEach(() => resetColorMemory());

describe("the Vita palette", () => {
  it("is 8 categorical tokens in order, a gray Other, a clay ramp and ink / gray / clay", () => {
    const vita = PALETTES.vita!;
    expect(vita.categorical).toEqual(["--series-1", "--series-2", "--series-3", "--series-4", "--series-5", "--series-6", "--series-7", "--series-8"]);
    expect(vita.other).toBe("--series-other");
    expect(vita.sequential).toHaveLength(5);
    expect(vita.diverging).toEqual(["--div-neg", "--div-mid", "--div-pos"]);
    const resolved = resolvePalette((t) => `v(${t})`);
    expect(resolved.categorical[0]).toBe("v(--series-1)");
    expect(resolved.other).toBe("v(--series-other)");
  });

  it("assigns first-seen values in rank order (clay first)", () => {
    expect(assignSlots("ds1|region", ["West", "East", "Central"])).toEqual([0, 1, 2]);
  });

  it("keeps a value's color when others are filtered away (color follows the value)", () => {
    assignSlots("ds1|region", ["West", "East", "Central", "South"]);
    // Filter West out: East stays blue (1), Central ochre (2), South teal (3).
    expect(assignSlots("ds1|region", ["East", "Central", "South"])).toEqual([1, 2, 3]);
    // A new value takes a slot nobody in this scope has.
    expect(assignSlots("ds1|region", ["North", "East"])).toEqual([4, 1]);
    // Other scopes are independent.
    expect(assignSlots("ds2|region", ["East"])).toEqual([0]);
  });

  it("without a scope, follows rank; past 8, -1 (the gray Other)", () => {
    const names = Array.from({ length: 10 }, (_, i) => `s${i}`);
    const slots = assignSlots(undefined, names);
    expect(slots.slice(0, CATEGORICAL_MAX)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
    expect(slots.slice(CATEGORICAL_MAX)).toEqual([-1, -1]);
  });

  it("folds the smallest series past 8 into one summed Other when the metric adds up", () => {
    const series = Array.from({ length: 10 }, (_, i) => ({ name: `s${i}`, values: [i + 1, i + 1] }));
    const { series: out, folded } = foldSeries(series, true);
    expect(folded).toBe(2);
    expect(out).toHaveLength(9);
    expect(out.slice(0, 8).map((s) => s.name)).toEqual(["s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9"]);
    expect(out[8]).toMatchObject({ name: OTHER_SERIES, values: [3, 3], other: true });
  });

  it("draws non-additive series past 8 in gray one by one (an average of averages would be wrong)", () => {
    const series = Array.from({ length: 9 }, (_, i) => ({ name: `s${i}`, values: [i + 1] }));
    const { series: out } = foldSeries(series, false);
    expect(out).toHaveLength(9);
    expect(out.filter((s) => s.other).map((s) => s.name)).toEqual(["s0"]);
  });
});

describe("what a change compares to", () => {
  it("names a whole month, quarter or year, else the dates", () => {
    expect(comparedTo("2026-11-01", "2026-11-30")).toBe("Nov 2026");
    expect(comparedTo("2026-07-01", "2026-09-30")).toBe("Q3 2026");
    expect(comparedTo("2025-01-01", "2025-12-31")).toBe("2025");
    expect(comparedTo("2026-09-10", "2026-10-10")).toMatch(/^Sep 10, 2026 – Oct 10, 2026$/);
    expect(comparedTo(null, null)).toBe("the period before");
  });
});
