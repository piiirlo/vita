// Client chart palettes (Part 20 round 2): /api/palettes and a project's chart colors.
import type { EffectivePalette } from "../charts/palette.ts";
import type { PaletteWarning } from "../palettes/validate.ts";
import { request } from "./http.ts";

export type { EffectivePalette } from "../charts/palette.ts";

export type Palette = {
  id: number;
  project_id: number;
  project_name: string;
  name: string;
  colors: string[];
  dark_colors: string[];
  /** Fixed colors by value ("Casablanca" -> "#1f4e9c"), matched case-insensitively. */
  value_colors: Record<string, string>;
  is_shared: boolean;
  /** The user may change or delete it. */
  can_edit: boolean;
  warnings: PaletteWarning[];
  created_at: string;
  updated_at: string;
};

export type PaletteInput = {
  name: string;
  colors: string[];
  dark_colors?: string[] | null;
  value_colors?: Record<string, string>;
  project_id?: number | null;
  is_shared?: boolean;
};

/** The JSON file of Export / Import. */
export type PaletteFile = {
  format: "vita-palette";
  version: 1;
  name: string;
  colors: string[];
  dark_colors?: string[] | null;
  value_colors?: Record<string, string>;
};

const json = (body: unknown) => JSON.stringify(body);

export const listPalettes = (projectId: number) => request<Palette[]>(`/api/palettes?project_id=${projectId}`);

export const createPalette = (input: PaletteInput) => request<Palette>("/api/palettes", { method: "POST", body: json(input) });

export const updatePalette = (id: number, input: PaletteInput) =>
  request<Palette>(`/api/palettes/${id}`, { method: "PUT", body: json(input) });

export const deletePalette = (id: number) => request<void>(`/api/palettes/${id}`, { method: "DELETE" });

export const exportPalette = (id: number) => request<PaletteFile>(`/api/palettes/${id}/export`);

export const importPalette = (projectId: number, file: PaletteFile) =>
  request<Palette>(`/api/palettes/import?project_id=${projectId}`, { method: "POST", body: json(file) });

export const getProjectPalette = (projectId: number) => request<EffectivePalette>(`/api/projects/${projectId}/palette`);

export const setProjectPalette = (projectId: number, paletteId: number | null) =>
  request<EffectivePalette>(`/api/projects/${projectId}/palette`, { method: "PUT", body: json({ palette_id: paletteId }) });
