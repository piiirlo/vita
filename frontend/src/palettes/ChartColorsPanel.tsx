import { Download, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import {
  deletePalette,
  exportPalette,
  getProjectPalette,
  importPalette,
  listPalettes,
  setProjectPalette,
  type EffectivePalette,
  type Palette,
  type PaletteFile,
} from "../api/palettes.ts";
import { errorText } from "../api/http.ts";
import { useAuth } from "../auth/auth.ts";
import ConfirmDialog from "../components/ConfirmDialog.tsx";
import { toast } from "../components/toast.ts";
import { Button } from "../components/ui/button.tsx";
import { ErrorAlert } from "../components/ui/alert.tsx";

const PaletteEditor = lazy(() => import("./PaletteEditor.tsx"));

/** A row of color chips (a palette's own colors: data, not theme colors). */
export function Swatches({ colors, label }: { colors: string[]; label: string }) {
  return (
    <span className="palette-swatches" role="img" aria-label={label}>
      {colors.map((c, i) => (
        <span key={i} style={{ background: c }} />
      ))}
    </span>
  );
}

/** The Vita palette's chips, from the theme's tokens. */
function VitaSwatches() {
  return (
    <span className="palette-swatches" role="img" aria-label="Vita colors">
      {Array.from({ length: 8 }, (_, i) => (
        <span key={i} style={{ background: `var(--series-${i + 1})` }} />
      ))}
    </span>
  );
}

function download(file: PaletteFile) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${file.name.replace(/[^\w-]+/g, "-").toLowerCase() || "palette"}.palette.json`;
  a.click();
  URL.revokeObjectURL(url);
}

/** Project settings > Chart colors (Part 20 round 2; Editors and above): the project's default
 * palette, its palettes and the shared ones, New / Import / Edit / Export / Delete. */
export default function ChartColorsPanel({ projectId }: { projectId: number }) {
  const { state } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;
  const [palettes, setPalettes] = useState<Palette[] | null>(null);
  const [current, setCurrent] = useState<EffectivePalette | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Palette | "new" | null>(null);
  const [deleting, setDeleting] = useState<Palette | null>(null);
  const [version, setVersion] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    Promise.all([listPalettes(projectId), getProjectPalette(projectId)]).then(
      ([list, effective]) => {
        if (!live) return;
        setPalettes(list);
        setCurrent(effective);
      },
      (err) => live && setError(errorText(err)),
    );
    return () => {
      live = false;
    };
  }, [projectId, version]);

  async function pick(value: string) {
    try {
      const next = await setProjectPalette(projectId, value ? Number(value) : null);
      setCurrent(next);
      toast.success(`Charts in this project now use ${next.name}`);
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  async function importFile(file: File) {
    try {
      const parsed = JSON.parse(await file.text()) as PaletteFile;
      const saved = await importPalette(projectId, { ...parsed, format: "vita-palette", version: 1 });
      toast.success(`Imported “${saved.name}”`);
      setVersion((v) => v + 1);
    } catch (err) {
      toast.error(err instanceof SyntaxError ? "That file isn't a palette (JSON)" : `Couldn't import: ${errorText(err)}`);
    }
  }

  async function exportOne(p: Palette) {
    try {
      download(await exportPalette(p.id));
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  return (
    <section className="chart-colors-panel" aria-labelledby="chart-colors-title">
      <div className="project-section">
        <h2 id="chart-colors-title">Chart colors</h2>
      </div>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      {palettes && current && (
        <div className="card chart-colors">
          <label className="chart-colors-default">
            <span>Charts in this project use</span>
            <select value={current.palette_id ?? ""} onChange={(e) => void pick(e.target.value)}>
              <option value="">Vita (built in)</option>
              {palettes.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.is_shared ? " (shared)" : ""}
                </option>
              ))}
            </select>
          </label>
          <p className="muted small">A dashboard can use another palette and its own value colors (Colors, on the dashboard).</p>

          <ul className="palette-list">
            <li className="palette-item">
              <VitaSwatches />
              <span className="palette-item-name">
                <strong>Vita</strong>
                <small className="muted">Built in, can't be changed</small>
              </span>
            </li>
            {palettes.map((p) => (
              <li className="palette-item" key={p.id}>
                <Swatches colors={p.colors} label={`${p.name} colors`} />
                <span className="palette-item-name">
                  <strong>{p.name}</strong>
                  <small className="muted">
                    {p.colors.length} colors
                    {Object.keys(p.value_colors).length ? ` · ${Object.keys(p.value_colors).length} fixed values` : ""}
                    {p.is_shared ? ` · shared${p.project_id !== projectId ? ` from ${p.project_name}` : ""}` : ""}
                    {p.warnings.length ? ` · ${p.warnings.length} ${p.warnings.length === 1 ? "warning" : "warnings"}` : ""}
                  </small>
                </span>
                <span className="palette-item-actions">
                  {p.can_edit && (
                    <Button size="sm" variant="ghost" onClick={() => setEditing(p)}>
                      <Pencil size={15} aria-hidden /> Edit
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => void exportOne(p)} aria-label={`Export ${p.name}`}>
                    <Download size={15} aria-hidden /> Export
                  </Button>
                  {p.can_edit && (
                    <Button size="sm" variant="ghost" onClick={() => setDeleting(p)} aria-label={`Delete ${p.name}`}>
                      <Trash2 size={15} aria-hidden /> Delete
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ul>

          <div className="chart-colors-actions">
            <Button size="sm" onClick={() => setEditing("new")}>
              <Plus size={15} aria-hidden /> New palette
            </Button>
            <Button size="sm" variant="ghost" onClick={() => fileRef.current?.click()}>
              <Upload size={15} aria-hidden /> Import
            </Button>
            <input
              ref={fileRef}
              type="file"
              accept=".json,application/json"
              hidden
              aria-label="Palette file to import"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void importFile(file);
              }}
            />
          </div>
        </div>
      )}

      {editing && (
        <Suspense fallback={null}>
          <PaletteEditor
            palette={editing === "new" ? null : editing}
            projectId={projectId}
            isAdmin={isAdmin}
            onClose={() => setEditing(null)}
            onSaved={() => {
              setEditing(null);
              setVersion((v) => v + 1);
            }}
          />
        </Suspense>
      )}
      {deleting && (
        <ConfirmDialog
          title={`Delete “${deleting.name}”?`}
          confirmLabel="Delete palette"
          onCancel={() => setDeleting(null)}
          onConfirm={async () => {
            await deletePalette(deleting.id);
            toast.success(`Deleted “${deleting.name}”`);
            setDeleting(null);
            setVersion((v) => v + 1);
          }}
        >
          Projects and dashboards using it go back to their project's palette, or to Vita.
        </ConfirmDialog>
      )}
    </section>
  );
}
