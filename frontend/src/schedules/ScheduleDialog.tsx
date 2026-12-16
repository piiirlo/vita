import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";
import {
  createSchedule,
  errorText,
  getSettings,
  listConnections,
  listRecipients,
  updateSchedule,
  type Connection,
  type Recipient,
  type Schedule,
  type ScheduleInput,
  type ScheduleKind,
} from "../api.ts";
import { useAuth } from "../auth/auth.ts";
import { toast } from "../components/toast.ts";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { Button } from "../components/ui/button.tsx";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";
import {
  EVERY_OPTIONS,
  WEEKDAYS,
  REPORT_FORMATS,
  formProblem,
  fromSchedule,
  newSchedule,
  parseEmails,
  toPayload,
  type ScheduleTarget,
} from "./scheduleForm.ts";

type Props = {
  /** A new one: what it reads. */
  kind?: ScheduleKind;
  target?: ScheduleTarget;
  /** Or one to edit. */
  existing?: Schedule;
  onClose(): void;
  onSaved?(schedule: Schedule): void;
};

/** Create or edit a scheduled report (a dashboard or a chart: values, table previews and chart
 * images, a PDF, or CSV only; always a link) or an alert (a chart's number or a SQL query's
 * number against a condition). Part 19. */
export default function ScheduleDialog({ kind = "report", target, existing, onClose, onSaved }: Props) {
  const auth = useAuth();
  const me = auth.state.status === "authenticated" ? auth.state.user.id : null;
  const isAdmin = auth.state.status === "authenticated" && auth.state.user.is_admin;
  const [input, setInput] = useState<ScheduleInput>(() =>
    existing ? fromSchedule(existing) : newSchedule(kind, target ?? { type: "sql", projectId: 0 }, me),
  );
  const [emailsText, setEmailsText] = useState((existing?.recipient_emails ?? []).join(", "));
  const [thresholdText, setThresholdText] = useState(String(input.threshold));
  const [people, setPeople] = useState<Recipient[] | null>(null);
  const [outsideAllowed, setOutsideAllowed] = useState(false);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [peopleKey, setPeopleKey] = useState(0);

  const isAlert = input.kind === "alert";
  const isSql = input.dashboard_id === null && input.chart_id === null;
  const projectId = input.project_id ?? existing?.project_id ?? 0;
  const set = (changes: Partial<ScheduleInput>) => setInput((s) => ({ ...s, ...changes }));

  useEffect(() => {
    let cancelled = false;
    Promise.all([listRecipients(projectId), getSettings(), isSql ? listConnections() : Promise.resolve([])])
      .then(([p, settings, conns]) => {
        if (cancelled) return;
        setPeople(p);
        setOutsideAllowed(settings.outside_emails);
        setConnections(conns);
        const first = conns[0];
        if (isSql && first) setInput((s) => (s.connection_id === null ? { ...s, connection_id: first.id } : s));
      })
      .catch((err: unknown) => !cancelled && setError(errorText(err)));
    return () => {
      cancelled = true;
    };
  }, [projectId, isSql]);

  // Back from adding someone's email address (the Users page, another tab): list them again.
  useEffect(() => {
    if (peopleKey === 0) return;
    let cancelled = false;
    listRecipients(projectId)
      .then((p) => !cancelled && setPeople(p))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [peopleKey, projectId]);
  useEffect(() => {
    if (!isAdmin) return;
    const onFocus = () => setPeopleKey((k) => k + 1);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [isAdmin]);

  function toggleRecipient(id: number, on: boolean) {
    set({ recipient_user_ids: on ? [...input.recipient_user_ids, id] : input.recipient_user_ids.filter((r) => r !== id) });
  }

  function toggleDay(day: number) {
    const days = input.weekdays.includes(day) ? input.weekdays.filter((d) => d !== day) : [...input.weekdays, day];
    set({ weekdays: days });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const full: ScheduleInput = {
      ...input,
      recipient_emails: outsideAllowed || existing ? parseEmails(emailsText) : [],
      threshold: Number(thresholdText),
    };
    const problem = formProblem(full);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload = toPayload(full);
      const saved = existing ? await updateSchedule(existing.id, payload) : await createSchedule(payload);
      toast.success(existing ? "Schedule saved" : isAlert ? "Alert created" : "Report scheduled");
      onSaved?.(saved);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const what = existing
    ? existing.target_name
    : target?.type === "dashboard"
      ? `Dashboard ${target.name}`
      : target?.type === "chart"
        ? `Chart ${target.name}`
        : "A SQL query";
  const title = existing ? `Edit ${isAlert ? "alert" : "report"}` : isAlert ? "Set an alert" : "Schedule a report";

  return (
    <Modal title={title} onClose={onClose} onSubmit={(e) => void submit(e)} wide>
      <p className="muted schedule-what">
        {what}
        {isAlert ? " — checked with your access; you're emailed when it crosses the line." : " — emailed with a link, with your access."}
      </p>
      {error && <ErrorAlert>{error}</ErrorAlert>}

      <label>
        Name
        <input value={input.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} required />
      </label>

      {isAlert && isSql && (
        <>
          <label>
            Connection
            <select value={input.connection_id ?? ""} onChange={(e) => set({ connection_id: Number(e.target.value) || null })}>
              {connections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            SQL that returns one number
            <textarea
              className="font-code"
              rows={4}
              value={input.sql ?? ""}
              onChange={(e) => set({ sql: e.target.value })}
              spellCheck={false}
            />
          </label>
          <p className="hint">The first column of the first row is the number. Read-only, with the usual timeout.</p>
        </>
      )}

      {isAlert && (
        <div className="row">
          <label className="grow">
            Notify when the number
            <select value={input.condition} onChange={(e) => set({ condition: e.target.value as ScheduleInput["condition"] })}>
              <option value="above">is above</option>
              <option value="below">is below</option>
              <option value="change">changes by more than (%)</option>
            </select>
          </label>
          <label className="grow">
            {input.condition === "change" ? "Percent" : "Value"}
            <input inputMode="decimal" value={thresholdText} onChange={(e) => setThresholdText(e.target.value)} />
          </label>
        </div>
      )}

      <fieldset className="schedule-when">
        <legend>When</legend>
        <div className="row">
          <label className="grow">
            {isAlert ? "Check" : "Send"}
            <select value={input.frequency} onChange={(e) => set({ frequency: e.target.value as ScheduleInput["frequency"] })}>
              {isAlert && <option value="every">Every few minutes / hours</option>}
              <option value="daily">Every day</option>
              <option value="weekly">Every week</option>
              <option value="monthly">Every month</option>
            </select>
          </label>
          {input.frequency === "every" ? (
            <label className="grow">
              How often
              <select value={input.every_minutes ?? 60} onChange={(e) => set({ every_minutes: Number(e.target.value) })}>
                {EVERY_OPTIONS.map((o) => (
                  <option key={o.minutes} value={o.minutes}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label>
              At
              <input type="time" value={input.time_of_day} onChange={(e) => set({ time_of_day: e.target.value })} required />
            </label>
          )}
          {input.frequency === "monthly" && (
            <label>
              Day
              <select value={input.day_of_month ?? 1} onChange={(e) => set({ day_of_month: Number(e.target.value) })}>
                {Array.from({ length: 31 }, (_, i) => i + 1).map((d) => (
                  <option key={d} value={d}>
                    {d === 31 ? "31 (last day)" : d}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        {input.frequency === "weekly" && (
          <div className="weekday-picker" role="group" aria-label="Days of the week">
            {WEEKDAYS.map((name, i) => (
              <button
                key={name}
                type="button"
                className={input.weekdays.includes(i + 1) ? "on" : undefined}
                aria-pressed={input.weekdays.includes(i + 1)}
                onClick={() => toggleDay(i + 1)}
              >
                {name}
              </button>
            ))}
          </div>
        )}
        {input.frequency !== "every" && <p className="hint">Times are in {input.timezone}.</p>}
      </fieldset>

      <fieldset className="schedule-recipients">
        <legend>Send to</legend>
        {people === null ? (
          <p className="muted">Loading people…</p>
        ) : (
          <ul aria-label="Vita users">
            {people.map((p) => (
              <li key={p.id}>
                <label className="checkbox" title={p.email ? undefined : "No email address"}>
                  <input
                    type="checkbox"
                    checked={input.recipient_user_ids.includes(p.id)}
                    onChange={(e) => toggleRecipient(p.id, e.target.checked)}
                  />
                  {p.name}
                  <small className="muted">{p.email ?? "no email address"}</small>
                </label>
                {!p.email && isAdmin && (
                  <Link className="small add-email" to={`/users?edit=${p.id}`} target="_blank" rel="noreferrer">
                    Add email
                  </Link>
                )}
              </li>
            ))}
          </ul>
        )}
        {outsideAllowed || emailsText ? (
          <label>
            Other email addresses
            <input
              value={emailsText}
              placeholder="name@company.com, …"
              onChange={(e) => setEmailsText(e.target.value)}
              disabled={!outsideAllowed}
            />
          </label>
        ) : (
          <p className="hint">Only Vita users: an admin can allow outside email addresses.</p>
        )}
      </fieldset>

      {isAlert ? (
        <div className="row schedule-options">
          <label className="checkbox">
            <input
              type="checkbox"
              checked={input.notify_back_to_normal}
              onChange={(e) => set({ notify_back_to_normal: e.target.checked })}
            />
            Also email when it's back to normal
          </label>
          <label>
            Quiet for (minutes) after an email
            <input
              type="number"
              min={0}
              value={input.cooldown_minutes}
              onChange={(e) => set({ cooldown_minutes: Math.max(0, Number(e.target.value) || 0) })}
            />
          </label>
        </div>
      ) : (
        <>
          <fieldset className="schedule-format">
            <legend>What to send</legend>
            {REPORT_FORMATS.filter((f) => f.value !== "pdf" || input.dashboard_id !== null).map((f) => (
              <label key={f.value} className="checkbox">
                <input
                  type="radio"
                  name="report-format"
                  value={f.value}
                  checked={input.format === f.value}
                  onChange={() => set({ format: f.value })}
                />
                <span>
                  {f.label}
                  <small className="muted"> — {f.hint}</small>
                </span>
              </label>
            ))}
          </fieldset>
          {input.format !== "csv" && (
            <label className="checkbox">
              <input type="checkbox" checked={input.include_csv} onChange={(e) => set({ include_csv: e.target.checked })} />
              Also attach the data as CSV
            </label>
          )}
        </>
      )}

      <ModalActions>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Saving…" : existing ? "Save" : isAlert ? "Create alert" : "Schedule"}
        </Button>
      </ModalActions>
    </Modal>
  );
}
