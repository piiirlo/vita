/**
 * Vita's logo (Part 20, design/vita-type-proposals.html). The wordmark: V, an I made of three
 * rising bars, T, and an A with no crossbar and a dot low inside. Letters take the text color
 * (currentColor); the bars and the dot are the fixed clay colors, the same in both themes.
 * The mark is the three bars alone. The bars are Vita's signature: the logo, the Grow loader
 * and the still bars of empty states, nowhere else.
 */

/** The clay of the bars, light to dark (tokens --clay-1 / --clay / --clay-3; the same values
 * are in public/ icons and the email header). Styles, not attributes: SVG presentation
 * attributes don't take var(). */
const BARS = [{ stroke: "var(--clay-1)" }, { stroke: "var(--clay)" }, { stroke: "var(--clay-3)" }] as const;
const DOT = { fill: "var(--clay)" } as const;

type SvgProps = { className?: string; title?: string };

/** "VITA" (296 × 90). Sized by CSS height; the width follows. title "" = decorative (inside
 * a link that already says "Vita home"). */
export function VitaWordmark({ className, title = "Vita" }: SvgProps) {
  return (
    <svg
      className={className}
      viewBox="0 0 296 90"
      role={title ? "img" : undefined}
      aria-label={title || undefined}
      aria-hidden={title ? undefined : true}
    >
      <g fill="none" strokeWidth="11" strokeLinecap="round" strokeLinejoin="round">
        <path d="M20 12 L45 78 L70 12" stroke="currentColor" />
        <path d="M95 62 L95 78" style={BARS[0]} />
        <path d="M112 44 L112 78" style={BARS[1]} />
        <path d="M129 12 L129 78" style={BARS[2]} />
        <path d="M150 12 L200 12 M175 12 L175 78" stroke="currentColor" />
        <path d="M222 78 L249 12 L276 78" stroke="currentColor" />
      </g>
      <circle cx="249" cy="61" r="6.5" style={DOT} />
    </svg>
  );
}

/** The three bars alone, in a square box (the wordmark's I, centered). */
export function VitaMark({ className, title }: SvgProps) {
  return (
    <svg
      className={className}
      viewBox="73 6 78 78"
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
    >
      <g fill="none" strokeWidth="11" strokeLinecap="round">
        <path d="M95 62 L95 78" style={BARS[0]} />
        <path d="M112 44 L112 78" style={BARS[1]} />
        <path d="M129 12 L129 78" style={BARS[2]} />
      </g>
    </svg>
  );
}
