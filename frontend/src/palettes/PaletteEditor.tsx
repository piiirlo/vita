import { ArrowDown, ArrowUp, Plus, Shuffle, TriangleAlert, X } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { createPalette, updatePalette, type Palette } from "../api/palettes.ts";
import { errorText } from "../api/http.ts";
import { toast } from "../components/toast.ts";
import { Button } from "../components/ui/button.tsx";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { darkVersion, isHex } from "./color.ts";
import PalettePreview from "./PalettePreview.tsx";
import { checkPalette, neighborScore, suggestOrder } from "./validate.ts";

const MAX = 12;
const MIN = 2;
const STARTER = ["#1f4e9c", "#d85a30"];

type Row = { light: string; dark: string; darkAuto: boolean };
type ValueRow = { value: string; color: string };

const rowOf = (light: string, dark?: string): Row => ({ light, dark: dark ?? darkVersion(light), darkAuto: dark === undefined || dark === darkVersion(light) });

/** Make or change a client palette (Part 20 round 2): 2-12 colors (picker or hex), their dark
 * versions (generated, editable), fixed colors for values, the checks as friendly warnings
 * (never blocking) with "Suggest a better order", and a live preview in both themes. */
export default function PaletteEditor({
  palette,
  projectId,
  isAdmin,
  onClose,
  onSaved,
}: {
  palette: Palette | null;
  projectId: number;
  isAdmin: boolean;
  onClose(): void;
  onSaved(p: Palette): void;
}) {
  const [name, setName] = useState(palette?.name ?? "");
  const [rows, setRows] = useState<Row[]>(() =>
    palette ? palette.colors.map((c, i) => rowOf(c, palette.dark_colors[i])) : STARTER.map((c) => rowOf(c)),
  );
  const [values, setValues] = useState<ValueRow[]>(() => Object.entries(palette?.value_colors ?? {}).map(([value, color]) => ({ value, color })));
  const [shared, setShared] = useState(palette?.is_shared ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = rows.every((r) => isHex(r.light) && isHex(r.dark));
  const lights = rows.map((r) => r.light.toLowerCase());
  const darks = rows.map((r) => r.dark.toLowerCase());
  const warnings = useMemo(() => (valid ? checkPalette(lights, darks) : []), [valid, lights.join(), darks.join()]); // eslint-disable-line react-hooks/exhaustive-deps

  function setLight(i: number, light: string) {
    setRows((rs) => rs.map((r, k) => (k !== i ? r : { ...r, light, dark: r.darkAuto && isHex(light) ? darkVersion(light) : r.dark })));
  }
  function setDark(i: number, dark: string) {
    setRows((rs) => rs.map((r, k) => (k !== i ? r : { ...r, dark, darkAuto: false })));
  }
  function move(i: number, by: number) {
    setRows((rs) => {
      const next = [...rs];
      const j = i + by;
      if (j < 0 || j >= next.length) return rs;
      [next[i], next[j]] = [next[j]!, next[i]!];
      return next;
    });
  }
  function suggest() {
    if (!valid) return;
    const order = suggestOrder(lights);
    const reordered = order.map((i) => rows[i]!);
    if (neighborScore(reordered.map((r) => r.light)) > neighborScore(lights) + 0.5) {
      setRows(reordered);
      toast.info("Colors reordered: neighbors are now easier to tell apart");
    } else {
      toast.info("This order already keeps neighbors apart best");
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setError("Give the palette a name.");
    if (!valid) return setError("Every color needs to be a hex color like #1f4e9c.");
    const fixed: Record<string, string> = {};
    for (const v of values) {
      if (!v.value.trim()) continue;
      if (!isHex(v.color)) return setError(`The color for “${v.value}” isn't a hex color.`);
      fixed[v.value.trim()] = v.color.toLowerCase();
    }
    setBusy(true);
    setError(null);
    const input = { name: name.trim(), colors: lights, dark_colors: darks, value_colors: fixed, is_shared: shared, project_id: projectId };
    try {
      const saved = palette ? await updatePalette(palette.id, input) : await createPalette(input);
      toast.success(`Saved “${saved.name}”`);
      onSaved(saved);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={palette ? `Edit “${palette.name}”` : "New palette"} onClose={onClose} onSubmit={(e) => void submit(e)} wide className="palette-editor">
      <label>
        <span>Name</span>
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="Audi" autoFocus />
      </label>

      <div className="palette-rows" role="list" aria-label="Colors">
        <div className="palette-row palette-row-head" aria-hidden>
          <span>#</span>
          <span>Color</span>
          <span>Dark mode</span>
          <span />
        </div>
        {rows.map((r, i) => (
          <div className="palette-row" role="listitem" key={i}>
            <span className="palette-index">{i + 1}</span>
            <span className="palette-color">
              <input type="color" aria-label={`Color ${i + 1}`} value={isHex(r.light) ? r.light : "#000000"} onChange={(e) => setLight(i, e.target.value)} />
              <input className="font-code" aria-label={`Color ${i + 1} hex`} value={r.light} onChange={(e) => setLight(i, e.target.value.trim())} maxLength={7} />
            </span>
            <span className="palette-color">
              <input type="color" aria-label={`Color ${i + 1} in dark mode`} value={isHex(r.dark) ? r.dark : "#000000"} onChange={(e) => setDark(i, e.target.value)} />
              {r.darkAuto ? (
                <small className="muted">Auto</small>
              ) : (
                <button type="button" className="link-button small" onClick={() => setRows((rs) => rs.map((x, k) => (k === i ? rowOf(x.light) : x)))}>
                  Back to auto
                </button>
              )}
            </span>
            <span className="palette-row-actions">
              <button type="button" className="icon" aria-label={`Move color ${i + 1} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                <ArrowUp size={16} aria-hidden />
              </button>
              <button type="button" className="icon" aria-label={`Move color ${i + 1} down`} disabled={i === rows.length - 1} onClick={() => move(i, 1)}>
                <ArrowDown size={16} aria-hidden />
              </button>
              <button type="button" className="icon" aria-label={`Remove color ${i + 1}`} disabled={rows.length <= MIN} onClick={() => setRows((rs) => rs.filter((_, k) => k !== i))}>
                <X size={16} aria-hidden />
              </button>
            </span>
          </div>
        ))}
        <div className="palette-rows-foot">
          <Button type="button" size="sm" disabled={rows.length >= MAX} onClick={() => setRows((rs) => [...rs, rowOf(rs[rs.length - 1]?.light ?? "#1f4e9c")])}>
            <Plus size={15} aria-hidden /> Add a color
          </Button>
          <Button type="button" size="sm" variant="ghost" disabled={!valid || rows.length < 3} onClick={suggest}>
            <Shuffle size={15} aria-hidden /> Suggest a better order
          </Button>
          <span className="muted small">
            {rows.length} of {MAX}. The first color draws single-series charts
          </span>
        </div>
      </div>

      {warnings.length > 0 && (
        <ul className="palette-warnings" aria-label="Checks">
          {warnings.map((w, i) => (
            <li key={i}>
              <TriangleAlert size={15} aria-hidden /> {w.message}
            </li>
          ))}
          <li className="muted small">Warnings only: you can still save</li>
        </ul>
      )}

      <PalettePreview colors={valid ? lights : []} darkColors={valid ? darks : []} />

      <fieldset className="palette-values">
        <legend>Fixed colors for values</legend>
        <p className="muted small">A value always gets its color, on every chart (“Casablanca” = blue). Case doesn't matter.</p>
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
        <Button type="button" size="sm" onClick={() => setValues((vs) => [...vs, { value: "", color: lights[0] ?? "#1f4e9c" }])}>
          <Plus size={15} aria-hidden /> Add a value
        </Button>
      </fieldset>

      {isAdmin && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} />
          Share with every project
        </label>
      )}

      {error && <ErrorAlert>{error}</ErrorAlert>}
      <ModalActions>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Saving…" : "Save palette"}
        </Button>
      </ModalActions>
    </Modal>
  );
}
