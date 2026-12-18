/**
 * Palette checks (Part 20 round 2): the Round 1 palette rules as friendly warnings that never
 * block a save. Same rules, thresholds and wording as backend/app/palettes/validate.py.
 */
import { contrast, deltaE, hueName, lab, lch, simulate, type Lab } from "./color.ts";

export type Theme = "light" | "dark";

export type PaletteWarning = {
  code: "contrast" | "lightness" | "chroma" | "similar" | "colorblind";
  message: string;
  theme: Theme;
  /** 1-based positions of the colors concerned. */
  colors: number[];
};

/** The card colors of the two themes (styles/tokens.css --surface): keep in step. */
export const SURFACE: Record<Theme, string> = { light: "#f7f6f4", dark: "#2f3135" };
const SURFACE_WORD: Record<Theme, string> = { light: "white", dark: "dark backgrounds" };
export const MIN_CONTRAST = 3;
const LIGHTNESS: Record<Theme, [number, number]> = { light: [30, 75], dark: [45, 88] };
const MIN_CHROMA = 15;
const MIN_DELTA_E = 15;
const MIN_NEIGHBOR_DELTA_E = 18;
const MIN_CVD_DELTA_E = 10;

const cvdClose = (a: string, b: string) =>
  (["protan", "deutan"] as const).some((k) => deltaE(simulate(a, k), simulate(b, k)) < MIN_CVD_DELTA_E);

export function checkColors(colors: string[], theme: Theme): PaletteWarning[] {
  const out: PaletteWarning[] = [];
  const note = theme === "dark" ? " in dark mode" : "";
  const [low, high] = LIGHTNESS[theme];
  const labs: Lab[] = colors.map(lab);
  colors.forEach((c, index) => {
    const i = index + 1;
    const [L, C] = lch(c);
    if (contrast(c, SURFACE[theme]) < MIN_CONTRAST) {
      out.push({ code: "contrast", message: `Color ${i}: this ${hueName(c)} is faint on ${SURFACE_WORD[theme]}`, theme, colors: [i] });
    } else if (L < low) {
      out.push({ code: "lightness", message: `Color ${i} is much darker than the others${note}`, theme, colors: [i] });
    } else if (L > high) {
      out.push({ code: "lightness", message: `Color ${i} is much lighter than the others${note}`, theme, colors: [i] });
    }
    if (C < MIN_CHROMA) out.push({ code: "chroma", message: `Color ${i} looks gray${note}: it can be mistaken for “Other”`, theme, colors: [i] });
  });
  for (let i = 0; i < colors.length; i++) {
    for (let j = i + 1; j < colors.length; j++) {
      const neighbors = j === i + 1;
      const d = deltaE(labs[i]!, labs[j]!);
      if (d < MIN_DELTA_E || (neighbors && d < MIN_NEIGHBOR_DELTA_E)) {
        const where = neighbors && d >= MIN_DELTA_E ? " and sit side by side" : "";
        out.push({ code: "similar", message: `Colors ${i + 1} and ${j + 1} look alike${where}${note}`, theme, colors: [i + 1, j + 1] });
      } else if (neighbors && cvdClose(colors[i]!, colors[j]!)) {
        out.push({ code: "colorblind", message: `Colors ${i + 1} and ${j + 1} look alike to colorblind readers${note}`, theme, colors: [i + 1, j + 1] });
      }
    }
  }
  return out;
}

export function checkPalette(colors: string[], darkColors: string[]): PaletteWarning[] {
  return [...checkColors(colors, "light"), ...checkColors(darkColors, "dark")];
}

/** How far apart two colors look, for anyone: the smaller of normal vision and the two
 * colorblind simulations (light theme colors). */
function separation(a: string, b: string): number {
  return Math.min(
    deltaE(lab(a), lab(b)),
    ...(["protan", "deutan"] as const).map((k) => deltaE(simulate(a, k), simulate(b, k))),
  );
}

/** "Suggest a better order": the first color stays first (it is the single-series color);
 * then each next color is the one that stands furthest from the previous (greedy), and a
 * swap pass keeps any change that raises the smallest gap between neighbors. Returns the
 * new order as indexes into `colors`. */
export function suggestOrder(colors: string[]): number[] {
  if (colors.length < 3) return colors.map((_, i) => i);
  const order = [0];
  const left = new Set(colors.map((_, i) => i).slice(1));
  while (left.size) {
    const last = colors[order[order.length - 1]!]!;
    let best = -1, bestD = -1;
    for (const i of left) {
      const d = separation(last, colors[i]!);
      if (d > bestD) [best, bestD] = [i, d];
    }
    order.push(best);
    left.delete(best);
  }
  const worst = (o: number[]) => Math.min(...o.slice(1).map((c, k) => separation(colors[o[k]!]!, colors[c]!)));
  let score = worst(order);
  for (let improved = true; improved; ) {
    improved = false;
    for (let a = 1; a < order.length; a++) {
      for (let b = a + 1; b < order.length; b++) {
        const next = [...order];
        [next[a], next[b]] = [next[b]!, next[a]!];
        const s = worst(next);
        if (s > score + 0.01) {
          order.splice(0, order.length, ...next);
          score = s;
          improved = true;
        }
      }
    }
  }
  return order;
}

/** The smallest gap between neighbors (for "the new order is better"). */
export function neighborScore(colors: string[]): number {
  if (colors.length < 2) return Infinity;
  return Math.min(...colors.slice(1).map((c, k) => separation(colors[k]!, c)));
}
