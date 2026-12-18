import { useLayoutEffect, useRef, type RefObject } from "react";
import { cn } from "../lib/cn.ts";

/** Where the loader sits, which also sets its size:
 * - page: 40px bars centered in the content area (below what the page already shows, beside
 *   the sidebar, down to the bottom of the window), label below;
 * - tile: 16px bars centered in their own box (a dashboard tile, a chart, a panel);
 * - inline: 16px bars with the label beside them (buttons, rows, a badge over a chart). */
export type LoaderPlace = "page" | "tile" | "inline";

type Props = {
  /** What is loading, in plain words ("Loading Sales"). Read by screen readers too. */
  label?: string;
  /** A second, quieter line ("Running 10 queries on Superstore"). */
  detail?: string;
  place?: LoaderPlace;
  /** Show the label (default) or keep it for screen readers only. */
  showLabel?: boolean;
  className?: string;
};

/** How long a page or tile loader stays invisible: fast loads never flash it. Its space is
 * reserved from the start (opacity only), so nothing moves when it appears. CSS: `.grow-wait`. */
export const LOADER_DELAY_MS = 200;

/**
 * The "Grow" loader (Part 20, design/vita-type-proposals.html): the logo's three rising bars
 * growing in turn. Static bars with prefers-reduced-motion (CSS). The one loading indicator
 * in Vita: pages, dashboards, charts, Send now.
 */
export default function GrowLoader({ label = "Loading…", detail, place = "page", showLabel = true, className }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useFillContentArea(ref, place === "page");
  return (
    <div
      ref={ref}
      role="status"
      aria-label={label}
      className={cn("grow-loader", `grow-${place}`, place !== "inline" && "grow-wait", className)}
    >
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

/** A page loader is as tall as the rest of the content area: from where it starts down to the
 * window's bottom, less the page's bottom padding (so no scrollbar), so its center is the
 * center of the space the page will fill. */
function useFillContentArea(ref: RefObject<HTMLDivElement | null>, on: boolean) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!on || !el) return;
    const fit = () => {
      const main = el.closest("main");
      const bottom = main ? parseFloat(getComputedStyle(main).paddingBottom) || 0 : 0;
      // Offsets, not getBoundingClientRect: the page entrance moves things with transforms.
      let top = 0;
      for (let n: HTMLElement | null = el; n; n = n.offsetParent as HTMLElement | null) top += n.offsetTop;
      el.style.minHeight = `${Math.max(160, window.innerHeight - top - bottom)}px`;
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [ref, on]);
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
