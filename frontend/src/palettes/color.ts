/**
 * Color math for client palettes (Part 20 round 2), kept in step with
 * backend/app/palettes/colors.py: hex <-> sRGB <-> CIELAB (D65), CIEDE2000, WCAG contrast,
 * colorblind simulation (Machado 2009, full severity, linear RGB), the generated dark-mode
 * version of a color, tints / shades, and plain color names for warnings.
 */

export type Lab = [number, number, number];
type Rgb = [number, number, number];

export const HEX = /^#[0-9a-fA-F]{6}$/;

export function isHex(value: string): boolean {
  return HEX.test(value.trim());
}

export function normalize(value: string): string {
  const v = value.trim();
  if (!HEX.test(v)) throw new Error(`${value} is not a color like #1f4e9c`);
  return v.toLowerCase();
}

function toRgb(hex: string): Rgb {
  const h = normalize(hex);
  return [parseInt(h.slice(1, 3), 16) / 255, parseInt(h.slice(3, 5), 16) / 255, parseInt(h.slice(5, 7), 16) / 255];
}

function toHex(rgb: Rgb): string {
  return `#${rgb.map((c) => Math.round(Math.min(1, Math.max(0, c)) * 255).toString(16).padStart(2, "0")).join("")}`;
}

const lin = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const gam = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
const f = (t: number) => (t > 216 / 24389 ? Math.cbrt(t) : ((24389 / 27) * t + 16) / 116);
const finv = (t: number) => (t ** 3 > 216 / 24389 ? t ** 3 : (116 * t - 16) / (24389 / 27));
const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;

function linearToLab(r: number, g: number, b: number): Lab {
  const x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047;
  const y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  const fx = f(x), fy = f(y), fz = f(z);
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
}

export function lab(hex: string): Lab {
  const [r, g, b] = toRgb(hex).map(lin) as Rgb;
  return linearToLab(r, g, b);
}

function labToLinear([L, a, b]: Lab): Rgb {
  const fy = (L + 16) / 116;
  const x = finv(fy + a / 500) * 0.95047, y = finv(fy), z = finv(fy - b / 200) * 1.08883;
  return [3.2406 * x - 1.5372 * y - 0.4986 * z, -0.9689 * x + 1.8758 * y + 0.0415 * z, 0.0557 * x - 0.204 * y + 1.057 * z];
}

/** [L, C, h°] */
export function lch(hex: string): [number, number, number] {
  const [L, a, b] = lab(hex);
  return [L, Math.hypot(a, b), ((deg(Math.atan2(b, a)) % 360) + 360) % 360];
}

const CVD: Record<"protan" | "deutan", [Rgb, Rgb, Rgb]> = {
  protan: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deutan: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
};

/** How a reader with protanopia / deuteranopia sees a color (Lab). */
export function simulate(hex: string, kind: "protan" | "deutan"): Lab {
  const rgb = toRgb(hex).map(lin);
  const out = CVD[kind].map((row) => Math.min(1, Math.max(0, row[0] * rgb[0]! + row[1] * rgb[1]! + row[2] * rgb[2]!))) as Rgb;
  return linearToLab(...out);
}

/** CIEDE2000. */
export function deltaE([L1, a1, b1]: Lab, [L2, a2, b2]: Lab): number {
  const c1 = Math.hypot(a1, b1), c2 = Math.hypot(a2, b2);
  const cm = (c1 + c2) / 2;
  const g = 0.5 * (1 - Math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)));
  const a1p = (1 + g) * a1, a2p = (1 + g) * a2;
  const c1p = Math.hypot(a1p, b1), c2p = Math.hypot(a2p, b2);
  const h1p = ((deg(Math.atan2(b1, a1p)) % 360) + 360) % 360;
  const h2p = ((deg(Math.atan2(b2, a2p)) % 360) + 360) % 360;
  const dL = L2 - L1, dC = c2p - c1p;
  let dh = 0;
  if (c1p * c2p !== 0) {
    dh = h2p - h1p;
    if (dh > 180) dh -= 360;
    else if (dh < -180) dh += 360;
  }
  const dH = 2 * Math.sqrt(c1p * c2p) * Math.sin(rad(dh / 2));
  const Lm = (L1 + L2) / 2, Cm = (c1p + c2p) / 2;
  let hm: number;
  if (c1p * c2p === 0) hm = h1p + h2p;
  else if (Math.abs(h1p - h2p) <= 180) hm = (h1p + h2p) / 2;
  else hm = h1p + h2p < 360 ? (h1p + h2p + 360) / 2 : (h1p + h2p - 360) / 2;
  const t = 1 - 0.17 * Math.cos(rad(hm - 30)) + 0.24 * Math.cos(rad(2 * hm)) + 0.32 * Math.cos(rad(3 * hm + 6)) - 0.2 * Math.cos(rad(4 * hm - 63));
  const sl = 1 + (0.015 * (Lm - 50) ** 2) / Math.sqrt(20 + (Lm - 50) ** 2);
  const sc = 1 + 0.045 * Cm;
  const sh = 1 + 0.015 * Cm * t;
  const rt = -2 * Math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)) * Math.sin(rad(60 * Math.exp(-(((hm - 275) / 25) ** 2))));
  return Math.sqrt((dL / sl) ** 2 + (dC / sc) ** 2 + (dH / sh) ** 2 + rt * (dC / sc) * (dH / sh));
}

export function luminance(hex: string): number {
  const [r, g, b] = toRgb(hex).map(lin) as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const inGamut = (rgb: Rgb) => rgb.every((c) => c >= -0.0005 && c <= 1.0005);

/** The color at (L, C, h), chroma reduced until it fits in sRGB. */
export function fromLch(L: number, C: number, h: number): string {
  for (let c = C; ; c = Math.max(0, c - 1)) {
    const rgb = labToLinear([L, c * Math.cos(rad(h)), c * Math.sin(rad(h))]);
    if (inGamut(rgb) || c <= 0) return toHex(rgb.map((v) => gam(Math.max(0, v))) as Rgb);
  }
}

/** A color's dark-mode version: lighter (L* +8, at least 58, at most 84), a touch less chroma,
 * same hue (#d85a30 -> about #e8744a, like the Vita palette's pairs). */
export function darkVersion(hex: string): string {
  const [L, C, h] = lch(hex);
  const target = L > 84 ? L : Math.min(84, Math.max(58, L + 8));
  return fromLch(target, C * 0.95, h);
}

/** `hex` mixed toward `to` by `amount` (0..1), in sRGB: a tint toward white, a shade toward
 * black. Same hue family, never a new hue. */
export function mix(hex: string, to: string, amount: number): string {
  const a = toRgb(hex), b = toRgb(to);
  return toHex(a.map((c, i) => c + (b[i]! - c) * amount) as Rgb);
}

/** A plain word for a color, for warnings ("this yellow is faint on white"). */
export function hueName(hex: string): string {
  const [L, C, h] = lch(hex);
  if (C < 12) return L > 25 && L < 85 ? "gray" : L <= 25 ? "black" : "white";
  if (h >= 30 && h < 80 && L < 45 && C < 50) return "brown";
  const names: [number, string][] = [
    [15, "pink"],
    [45, "red"],
    [80, "orange"],
    [110, "yellow"],
    [165, "green"],
    [215, "teal"],
    [300, "blue"],
    [335, "purple"],
    [361, "pink"],
  ];
  for (const [limit, name] of names) if (h < limit) return name === "blue" && L < 35 ? "navy" : name;
  return "color";
}
