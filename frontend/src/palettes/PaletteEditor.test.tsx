import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const createPalette = vi.fn();
vi.mock("../api/palettes.ts", () => ({
  createPalette: (...args: unknown[]) => createPalette(...args) as unknown,
  updatePalette: vi.fn(),
}));

import PaletteEditor from "./PaletteEditor.tsx";
import { darkVersion } from "./color.ts";

describe("PaletteEditor", () => {
  beforeEach(() => createPalette.mockReset());

  it("warns without blocking, previews both themes and saves the colors with their dark versions", async () => {
    createPalette.mockImplementation((input: { name: string }) => Promise.resolve({ ...input, id: 1 }));
    const onSaved = vi.fn();
    render(<PaletteEditor palette={null} projectId={3} isAdmin={false} onClose={() => {}} onSaved={onSaved} />);

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Audi" } });
    fireEvent.change(screen.getByLabelText("Color 1 hex"), { target: { value: "#bb0a30" } });
    fireEvent.change(screen.getByLabelText("Color 2 hex"), { target: { value: "#f5e663" } });

    expect(await screen.findByText("Color 2: this yellow is faint on white")).toBeInTheDocument();
    expect(screen.getByText("Warnings only: you can still save")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Bar chart, light" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Pie chart, dark" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Share with every project")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save palette" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(createPalette).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Audi",
        project_id: 3,
        colors: ["#bb0a30", "#f5e663"],
        dark_colors: [darkVersion("#bb0a30"), darkVersion("#f5e663")],
        value_colors: {},
        is_shared: false,
      }),
    );
  });

  it("keeps a picked dark color and offers going back to auto", () => {
    render(<PaletteEditor palette={null} projectId={3} isAdmin onClose={() => {}} onSaved={() => {}} />);
    expect(screen.getAllByText("Auto")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Color 1 in dark mode"), { target: { value: "#ffffff" } });
    expect(screen.getAllByText("Auto")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Back to auto" }));
    expect(screen.getAllByText("Auto")).toHaveLength(2);
    expect(screen.getByLabelText("Share with every project")).toBeInTheDocument();
  });
});
