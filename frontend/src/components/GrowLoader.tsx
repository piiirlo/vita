import { cn } from "../lib/cn.ts";

type Props = {
  /** What is loading, in plain words ("Loading Sales"). Read by screen readers too. */
  label?: string;
  /** A second, quieter line ("Running 10 queries on Superstore"). */
  detail?: string;
  /** md = 40px bars (pages, dashboards); sm = 16px (tiles, buttons, inline). */
  size?: "sm" | "md";
  /** Show the label next to the bars (default) or keep it for screen readers only. */
  showLabel?: boolean;
  className?: string;
};

/**
 * The "Grow" loader (Part 20, design/vita-type-proposals.html): the logo's three rising bars
 * growing in turn. Static bars with prefers-reduced-motion (CSS). The one loading indicator
 * in Vita: pages, dashboards, charts, Send now.
 */
export default function GrowLoader({ label = "Loading…", detail, size = "md", showLabel = true, className }: Props) {
  return (
    <div role="status" aria-label={label} className={cn("grow-loader", size === "sm" && "grow-sm", className)}>
      <span className="grow-bars" aria-hidden>
        <span className="grow-s1" />
        <span className="grow-s2" />
        <span className="grow-s3" />
      </span>
      {showLabel && (
        <span className="grow-text" aria-hidden>
          <span className="grow-title">{label}</span>
          {detail && <span className="grow-detail">{detail}</span>}
        </span>
      )}
    </div>
  );
}

/** The still bars of empty states (neutral, no motion): an invitation, not a status. */
export function StillBars({ className }: { className?: string }) {
  return (
    <span className={cn("still-bars", className)} aria-hidden>
      <span />
      <span />
      <span />
    </span>
  );
}
