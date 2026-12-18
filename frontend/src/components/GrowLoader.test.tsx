import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { readSource } from "../test/readSource.ts";
import GrowLoader from "./GrowLoader.tsx";

describe("GrowLoader", () => {
  it("is a page loader by default: centered, label below, shown after the delay", () => {
    render(<GrowLoader label="Loading projects…" />);
    const el = screen.getByRole("status", { name: "Loading projects…" });
    expect(el.className).toContain("grow-page");
    expect(el.className).toContain("grow-wait");
    // Fills the rest of the content area (at least 160px), so its center is the area's.
    expect(parseFloat(el.style.minHeight)).toBeGreaterThanOrEqual(160);
    expect(screen.getByText("Loading projects…")).toBeInTheDocument();
  });

  it("centers in its tile, and stays inline (no delay) in buttons", () => {
    const { rerender } = render(<GrowLoader place="tile" label="Loading the chart" showLabel={false} />);
    const tile = screen.getByRole("status", { name: "Loading the chart" });
    expect(tile.className).toContain("grow-tile");
    expect(tile.style.minHeight).toBe("");
    rerender(<GrowLoader place="inline" label="Logging in…" />);
    const inline = screen.getByRole("status", { name: "Logging in…" });
    expect(inline.className).toContain("grow-inline");
    expect(inline.className).not.toContain("grow-wait");
  });

  it("waits 200ms before showing, holding its space (opacity only)", async () => {
    const css = await readSource("styles/components.css");
    expect(css).toMatch(/\.grow-wait \{\s*animation: grow-appear [^;]* 0\.2s both;/);
    expect(css).toMatch(/@keyframes grow-appear \{\s*from \{\s*opacity: 0;/);
    // Label: muted, 14px.
    expect(css).toMatch(/\.grow-title \{\s*font: 400 14px\/1\.4 var\(--font-ui\);\s*color: var\(--text-muted\);/);
  });
});
