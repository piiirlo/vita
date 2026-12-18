import { expandColors } from "../charts/palette.ts";

/** Live preview of a palette (Part 20 round 2): a bar, a line and a pie chart, in the light
 * and the dark theme side by side (each a theme island, so its card and text are that
 * theme's). Plain SVG: the editor stays out of the ECharts chunk. The colors are the
 * palette's own (data), drawn as the charts would: fills past the palette's length are its
 * shades and tints. */
export default function PalettePreview({ colors, darkColors }: { colors: string[]; darkColors: string[] }) {
  return (
    <div className="palette-preview" aria-label="Preview in light and dark">
      <ThemePreview theme="light" colors={expandColors(colors, "light")} />
      <ThemePreview theme="dark" colors={expandColors(darkColors, "dark")} />
    </div>
  );
}

const BAR_HEIGHTS = [0.62, 0.84, 0.48, 0.71, 0.36, 0.92, 0.55, 0.44, 0.78, 0.3, 0.66, 0.5];
const LINES = [
  [0.3, 0.45, 0.4, 0.62, 0.58, 0.75],
  [0.55, 0.5, 0.66, 0.6, 0.72, 0.68],
  [0.15, 0.25, 0.22, 0.35, 0.42, 0.4],
];
const SLICES = [0.3, 0.22, 0.16, 0.12, 0.08, 0.06, 0.06];

function ThemePreview({ theme, colors }: { theme: "light" | "dark"; colors: string[] }) {
  const bars = colors.slice(0, 12);
  const w = 150, h = 84;
  const barW = (w - 8) / bars.length;
  const lineColors = colors.slice(0, 3);
  const slices = colors.slice(0, SLICES.length);
  let angle = -Math.PI / 2;
  const total = SLICES.slice(0, slices.length).reduce((a, b) => a + b, 0);
  return (
    <div className="palette-preview-card" data-theme={theme}>
      <span className="palette-preview-label">{theme === "light" ? "Light" : "Dark"}</span>
      <div className="palette-preview-charts">
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Bar chart, ${theme}`}>
          <line x1="0" x2={w} y1={h - 0.5} y2={h - 0.5} className="palette-preview-axis" />
          {bars.map((c, i) => {
            const bh = BAR_HEIGHTS[i % BAR_HEIGHTS.length]! * (h - 6);
            return <rect key={i} x={4 + i * barW + barW * 0.15} y={h - bh} width={barW * 0.7} height={bh} rx={Math.min(3, barW * 0.2)} fill={c} />;
          })}
        </svg>
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Line chart, ${theme}`}>
          <line x1="0" x2={w} y1={h - 0.5} y2={h - 0.5} className="palette-preview-axis" />
          {lineColors.map((c, i) => (
            <polyline
              key={i}
              fill="none"
              stroke={c}
              strokeWidth="2.4"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={LINES[i]!.map((v, k) => `${6 + (k * (w - 12)) / 5},${h - 4 - v * (h - 10)}`).join(" ")}
            />
          ))}
        </svg>
        <svg viewBox="0 0 84 84" role="img" aria-label={`Pie chart, ${theme}`}>
          {slices.map((c, i) => {
            const share = SLICES[i]! / total;
            const a0 = angle, a1 = angle + share * Math.PI * 2;
            angle = a1;
            const large = a1 - a0 > Math.PI ? 1 : 0;
            const p = (a: number, r: number) => `${42 + r * Math.cos(a)},${42 + r * Math.sin(a)}`;
            return <path key={i} d={`M ${p(a0, 38)} A 38 38 0 ${large} 1 ${p(a1, 38)} L ${p(a1, 20)} A 20 20 0 ${large} 0 ${p(a0, 20)} Z`} fill={c} className="palette-preview-slice" />;
          })}
        </svg>
      </div>
    </div>
  );
}
