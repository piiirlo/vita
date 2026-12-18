import { Plus, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import type { Dashboard } from "../api/dashboards.ts";
import { errorText } from "../api/http.ts";
import { listPalettes, type Palette } from "../api/palettes.ts";
import { Button } from "../components/ui/button.tsx";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";
import { Swatches } from "./ChartColorsPanel.tsx";
import { isHex } from "./color.ts";

type ValueRow = { value: string; color: string };

/** A dashboard's colors (Part 20 round 2; Editors): another palette than the project's, and
 * fixed colors for values that beat the palette's own. */
export default function DashboardColorsDialog({
  dashboard,
  onClose,
  onSave,
}: {
  dashboard: Dashboard;
  onClose(): void;
  onSave(patch: { palette_id: number | null; value_colors: Record<string, string> }): Promise<boolean>;
}) {
  const [palettes, setPalettes] = useState<Palette[] | null>(null);
  const [paletteId, setPaletteId] = useState<number | null>(dashboard.palette_id ?? null);
  const [values, setValues] = useState<ValueRow[]>(() => Object.entries(dashboard.value_colors ?? {}).map(([value, color]) => ({ value, color })));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!dashboard.project_id) return setPalettes([]);
    let live = true;
    listPalettes(dashboard.project_id).then(
      (list) => live && setPalettes(list),
      (err) => live && setError(errorText(err)),
    );
    return () => {
      live = false;
    };
  }, [dashboard.project_id]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const fixed: Record<string, string> = {};
    for (const v of values) {
      if (!v.value.trim()) continue;
      if (!isHex(v.color)) return setError(`The color for “${v.value}” isn't a hex color like #1f4e9c.`);
      fixed[v.value.trim()] = v.color.toLowerCase();
    }
    setBusy(true);
    if (await onSave({ palette_id: paletteId, value_colors: fixed })) onClose();
    else setBusy(false);
  }

  const chosen = palettes?.find((p) => p.id === paletteId);
  return (
    <Modal title="Dashboard colors" onClose={onClose} onSubmit={(e) => void submit(e)}>
      <label>
        <span>Palette</span>
        <select value={paletteId ?? ""} onChange={(e) => setPaletteId(e.target.value ? Number(e.target.value) : null)} disabled={!palettes}>
          <option value="">The project's palette</option>
          {palettes?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
              {p.is_shared ? " (shared)" : ""}
            </option>
          ))}
        </select>
      </label>
      {chosen && <Swatches colors={chosen.colors} label={`${chosen.name} colors`} />}
      <p className="muted small">New palettes are made in the project's Chart colors.</p>

      <fieldset className="palette-values">
        <legend>Fixed colors for values</legend>
        <p className="muted small">On this dashboard only. They win over the palette's own value colors. Case doesn't matter.</p>
        {values.map((v, i) => (
          <div className="palette-value-row" key={i}>
            <input aria-label={`Value ${i + 1}`} value={v.value} placeholder="Casablanca" onChange={(e) => setValues((vs) => vs.map((x, k) => (k === i ? { ...x, value: e.target.value } : x)))} />
            <input type="color" aria-label={`Color of value ${i + 1}`} value={isHex(v.color) ? v.color : "#000000"} onChange={(e) => setValues((vs) => vs.map((x, k) => (k === i ? { ...x, color: e.target.value } : x)))} />
            <input className="font-code" aria-label={`Color of value ${i + 1} hex`} value={v.color} maxLength={7} onChange={(e) => setValues((vs) => vs.map((x, k) => (k === i ? { ...x, color: e.target.value.trim() } : x)))} />
            <button type="button" className="icon" aria-label={`Remove value ${i + 1}`} onClick={() => setValues((vs) => vs.filter((_, k) => k !== i))}>
              <X size={16} aria-hidden />
            </button>
          </div>
        ))}
        <Button type="button" size="sm" onClick={() => setValues((vs) => [...vs, { value: "", color: "#1f4e9c" }])}>
          <Plus size={15} aria-hidden /> Add a value
        </Button>
      </fieldset>

      {error && <ErrorAlert>{error}</ErrorAlert>}
      <ModalActions>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Saving…" : "Save colors"}
        </Button>
      </ModalActions>
    </Modal>
  );
}
