import { describe, expect, it } from "vitest";
import { assignSlots, expandColors, fixedColor, resetColorMemory, resolveEffective, type EffectivePalette } from "../charts/palette.ts";
import { pickSeriesColor } from "../charts/colorRules.ts";
import { darkVersion, hueName, lch } from "./color.ts";
import { checkPalette, neighborScore, suggestOrder } from "./validate.ts";

// Results of backend/app/palettes (dark_version, check_palette, hue_name) for the same
// colors: the two validators must agree.
const BACKEND = {
  audi: {
    colors: ["#bb0a30", "#2f3c47", "#8c9aa6", "#d0a85c"],
    dark: ["#f1555d", "#808d99", "#a2afbb", "#e6be75"],
    warnings: [
      ["lightness", "light", [2]],
      ["chroma", "light", [2]],
      ["contrast", "light", [3]],
      ["chroma", "light", [3]],
      ["contrast", "light", [4]],
      ["chroma", "dark", [2]],
      ["chroma", "dark", [3]],
      ["similar", "dark", [2, 3]],
    ],
  },
  faint: {
    colors: ["#f5e663", "#1f4e9c", "#1f4f9d"],
    dark: ["#f5e66a", "#6e88da", "#6d88da"],
    warnings: [
      ["contrast", "light", [1]],
      ["similar", "light", [2, 3]],
      ["lightness", "dark", [1]],
      ["similar", "dark", [2, 3]],
    ],
  },
  cvd: {
    colors: ["#d85a30", "#5f8a3a", "#2b6cb0"],
    dark: ["#ee7248", "#769f51", "#5b8dd1"],
    warnings: [
      ["colorblind", "light", [1, 2]],
      ["colorblind", "dark", [1, 2]],
    ],
  },
} as const;

const hexDistance = (a: string, b: string) =>
  Math.max(...[1, 3, 5].map((i) => Math.abs(parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16))));

describe("palette checks match the backend", () => {
  for (const [name, c] of Object.entries(BACKEND)) {
    it(`${name}: dark versions and warnings`, () => {
      const dark = c.colors.map(darkVersion);
      dark.forEach((d, i) => expect(hexDistance(d, c.dark[i]!)).toBeLessThanOrEqual(1));
      const got = checkPalette([...c.colors], [...c.dark]).map((w) => [w.code, w.theme, w.colors]);
      expect(got).toEqual(c.warnings);
    });
  }

  it("words warnings plainly", () => {
    const messages = checkPalette([...BACKEND.faint.colors], [...BACKEND.faint.dark]).map((w) => w.message);
    expect(messages).toContain("Color 1: this yellow is faint on white");
    expect(messages).toContain("Colors 2 and 3 look alike");
    expect(checkPalette([...BACKEND.cvd.colors], [...BACKEND.cvd.dark])[0]!.message).toBe("Colors 1 and 2 look alike to colorblind readers");
    expect(["#d85a30", "#f5e663", "#1f4e9c", "#888888", "#5f8a3a"].map(hueName)).toEqual(["orange", "yellow", "navy", "gray", "green"]);
  });
});

describe("suggest a better order", () => {
  it("keeps the first color and raises the smallest neighbor gap", () => {
    const colors = ["#d85a30", "#e07040", "#1f4e9c", "#2a5fb0", "#5f8a3a"];
    const order = suggestOrder(colors);
    expect(order[0]).toBe(0);
    expect([...order].sort()).toEqual([0, 1, 2, 3, 4]);
    expect(neighborScore(order.map((i) => colors[i]!))).toBeGreaterThan(neighborScore(colors));
  });
});

describe("fill-in shades", () => {
  const two = ["#bb0a30", "#2f3c47"];

  it("fills with tints and shades of the palette's own colors, up to 3 per color", () => {
    const light = expandColors(two, "light");
    expect(light).toHaveLength(6);
    expect(light.slice(0, 2)).toEqual(two);
    // Every added color keeps the hue of its base (never a new hue).
    light.slice(2).forEach((c, i) => {
      const base = two[i % 2]!;
      const hueGap = Math.abs(((lch(c)[2] - lch(base)[2] + 540) % 360) - 180);
      expect(hueGap).toBeLessThan(12);
      expect(c).not.toBe(base);
    });
    // Shades first in light mode (darker), tints first in dark mode (lighter).
    expect(lch(light[2]!)[0]).toBeLessThan(lch(two[0]!)[0]);
    expect(lch(expandColors(two, "dark")[2]!)[0]).toBeGreaterThan(lch(two[0]!)[0]);
  });

  it("stops at 12 and past that series go to the gray Other", () => {
    expect(expandColors(Array.from({ length: 5 }, () => "#1f4e9c"), "light")).toHaveLength(12);
    resetColorMemory();
    const size = expandColors(two, "light").length;
    const slots = assignSlots(undefined, ["a", "b", "c", "d", "e", "f", "g"], size);
    expect(slots).toEqual([0, 1, 2, 3, 4, 5, -1]);
  });
});

describe("which colors charts draw with", () => {
  const read = (token: string) => (token === "--series-other" ? "#9a9a9a" : token.startsWith("--series-") ? `#00000${token.slice(-1)}` : "#f7f6f4");
  const audi: EffectivePalette = {
    source: "project",
    palette_id: 7,
    name: "Audi",
    colors: ["#bb0a30", "#2f3c47"],
    dark_colors: ["#f1555d", "#808d99"],
    value_colors: { Casablanca: "#1f4e9c" },
  };

  it("uses Vita without a palette, and the client's colors per theme", () => {
    expect(resolveEffective(null, "light", read).categorical[0]).toBe("#000001");
    expect(resolveEffective(audi, "light", read).categorical.slice(0, 2)).toEqual(["#bb0a30", "#2f3c47"]);
    expect(resolveEffective(audi, "dark", read).categorical.slice(0, 2)).toEqual(["#f1555d", "#808d99"]);
    expect(resolveEffective(audi, "light", read).other).toBe("#9a9a9a");
  });

  it("a fixed value color beats the user's pick and the slot, case-insensitively", () => {
    const p = resolveEffective(audi, "light", read);
    expect(fixedColor(p, "CASABLANCA ")).toBe("#1f4e9c");
    expect(pickSeriesColor({ series_colors: { casablanca: 2 } }, "casablanca", 0, p.categorical, p)).toBe("#1f4e9c");
    expect(pickSeriesColor({}, "Rabat", 1, p.categorical, p)).toBe("#2f3c47");
    expect(pickSeriesColor({}, "Fes", -1, p.categorical, p)).toBe("#9a9a9a");
    // Dark mode gets the value color's dark version.
    expect(fixedColor(resolveEffective(audi, "dark", read), "casablanca")).toBe(darkVersion("#1f4e9c"));
  });

  it("Vita with only a dashboard's value colors keeps the Vita series", () => {
    const p = resolveEffective({ ...audi, source: "vita", palette_id: null, colors: [], dark_colors: [] }, "light", read);
    expect(p.categorical).toHaveLength(8);
    expect(fixedColor(p, "casablanca")).toBe("#1f4e9c");
  });
});
