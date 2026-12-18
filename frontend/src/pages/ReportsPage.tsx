import { BellRing, History, Pause, Play, Send } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import {
  deleteSchedule,
  errorText,
  listScheduleRuns,
  listSchedules,
  pauseSchedule,
  resumeSchedule,
  runSchedule,
  type Schedule,
  type ScheduleRun,
} from "../api.ts";
import ConfirmDialog from "../components/ConfirmDialog.tsx";
import GrowLoader from "../components/GrowLoader.tsx";
import EmptyState from "../components/EmptyState.tsx";
import { toast } from "../components/toast.ts";
import { Button } from "../components/ui/button.tsx";
import { usePageTitle } from "../components/usePageTitle.ts";
import { projectPath } from "../projects/paths.ts";
import { useProject } from "../projects/projectContext.ts";
import { atLeast, useRole } from "../projects/roles.ts";
import ScheduleDialog from "../schedules/ScheduleDialog.tsx";
import { RUN_LABELS, conditionText, statusOf } from "../schedules/scheduleForm.ts";
import PageHeader from "../shell/PageHeader.tsx";

function when(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function targetLink(s: Schedule): string | null {
  if (s.dashboard_id) return projectPath(`/dashboards/${s.dashboard_id}`);
  if (s.chart_id) return projectPath(`/charts/${s.chart_id}`);
  return null;
}

const FOLLOW_UP_MS = [4_000, 10_000, 25_000];

/** "Reports & alerts" (Part 19): every schedule of the project (Viewers: those sent to them),
 * pause / resume, edit, "Send now", delete and the run history. */
export default function ReportsPage() {
  usePageTitle("Reports & alerts");
  const project = useProject();
  const canEdit = atLeast(useRole(), "editor");
  const [items, setItems] = useState<Schedule[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Schedule | null>(null);
  const [newAlert, setNewAlert] = useState(false);
  const [toDelete, setToDelete] = useState<Schedule | null>(null);
  const [history, setHistory] = useState<{ id: number; runs: ScheduleRun[] | null } | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reload = () => setReloadKey((k) => k + 1);
  // "Send now" is queued for the scheduler: look again a few times while it sends.
  const followUps = useRef<number[]>([]);
  const historyId = useRef<number | null>(null);
  useEffect(() => () => followUps.current.forEach((t) => window.clearTimeout(t)), []);

  useEffect(() => {
    let cancelled = false;
    listSchedules()
      .then((data) => {
        if (cancelled) return;
        setItems(data);
        setError(null);
      })
      .catch((err: unknown) => !cancelled && setError(errorText(err)));
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  async function act(s: Schedule, action: () => Promise<unknown>, done: string) {
    setBusy(s.id);
    try {
      await action();
      toast.success(done);
      reload();
      if (history?.id === s.id) void openHistory(s.id);
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  async function sendNow(s: Schedule) {
    setBusy(s.id);
    try {
      await runSchedule(s.id);
      toast.success(s.kind === "alert" ? "Checking now: the result shows in its history." : "Queued: it goes out within a few seconds.");
      reload();
      if (history?.id === s.id) void openHistory(s.id);
      for (const delay of FOLLOW_UP_MS) {
        followUps.current.push(
          window.setTimeout(() => {
            reload();
            if (historyId.current === s.id) void openHistory(s.id);
          }, delay),
        );
      }
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  function closeHistory() {
    historyId.current = null;
    setHistory(null);
  }

  async function openHistory(id: number) {
    historyId.current = id;
    setHistory((h) => (h?.id === id ? h : { id, runs: null }));
    try {
      const runs = await listScheduleRuns(id);
      setHistory((h) => (h?.id === id ? { id, runs } : h));
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  async function confirmDelete(s: Schedule) {
    await deleteSchedule(s.id);
    toast.success(`Deleted "${s.name}".`);
    setToDelete(null);
    reload();
  }

  return (
    <div>
      <PageHeader
        eyebrow="Share"
        title="Reports & alerts"
        actions={
          canEdit && project ? (
            <Button variant="primary" onClick={() => setNewAlert(true)}>
              <BellRing size={16} aria-hidden /> New SQL alert
            </Button>
          ) : undefined
        }
      />
      {canEdit && (
        <p className="muted schedules-intro">
          Schedule a report from a dashboard or a chart; set an alert on a big number or a gauge, or here on a SQL query.
        </p>
      )}

      {error && <p className="alert alert-error">Error: {error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}

      {items?.length === 0 && (
        <EmptyState title={canEdit ? "Send a dashboard on a schedule" : "Nothing is sent to you yet"}>
          {canEdit
            ? "Open a dashboard or a chart and pick “Schedule report”, or set an alert on a number."
            : "Reports and alerts sent to you will be listed here."}
        </EmptyState>
      )}

      {items && items.length > 0 && (
        <table className="data-table schedules-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>When</th>
              <th>Recipients</th>
              <th>Status</th>
              <th>Last run</th>
              <th>Next</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((s, index) => {
              const status = statusOf(s);
              const link = targetLink(s);
              const count = s.recipients.length + s.recipient_emails.length;
              return (
                <Fragment key={s.id}>
                  <tr className="stagger-item" data-enter={Math.min(index, 12)}>
                    <td>
                      <span className="tag">{s.kind === "alert" ? "Alert" : "Report"}</span>{" "}
                      <strong className="row-title">{s.name}</strong>
                      <div className="muted small">
                        {link ? <Link to={link}>{s.target_name}</Link> : s.target_name}
                        {s.kind === "alert" && ` · ${conditionText(s)}`}
                        {s.owner_name && ` · runs as ${s.owner_name}`}
                      </div>
                    </td>
                    <td>{s.schedule_text}</td>
                    <td title={[...s.recipients.map((r) => r.name), ...s.recipient_emails].join(", ")}>
                      {count === 1 ? "1 person" : `${count} people`}
                    </td>
                    <td>
                      <span className={`tag schedule-status-${status.tone}`}>{status.label}</span>
                      {s.stopped_reason && <div className="small schedule-stopped">Error: {s.stopped_reason}</div>}
                    </td>
                    <td>
                      {s.last_run ? (
                        <>
                          {s.last_run.status === "queued" || s.last_run.status === "running" ? (
                            <GrowLoader place="inline" label={RUN_LABELS[s.last_run.status]} />
                          ) : (
                            <span className={s.last_run.status === "failed" ? "schedule-failed" : undefined}>
                              {s.last_run.status === "failed" ? "Error: " : ""}
                              {RUN_LABELS[s.last_run.status]}
                            </span>
                          )}
                          <div className="muted small">{when(s.last_run.started_at)}</div>
                        </>
                      ) : (
                        <span className="muted">Never</span>
                      )}
                    </td>
                    <td>{s.is_paused || s.stopped_reason ? "—" : when(s.next_run_at)}</td>
                    <td className="actions">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-expanded={history?.id === s.id}
                        onClick={() => (history?.id === s.id ? closeHistory() : void openHistory(s.id))}
                      >
                        <History size={15} aria-hidden /> History
                      </Button>
                      {s.can_edit && (
                        <>
                          {!s.stopped_reason && (
                            <Button size="sm" variant="ghost" disabled={busy === s.id} onClick={() => void sendNow(s)}>
                              {busy === s.id ? (
                                <GrowLoader place="inline" label="Queuing…" showLabel={false} />
                              ) : (
                                <Send size={15} aria-hidden />
                              )}{" "}
                              {s.kind === "alert" ? "Check now" : "Send now"}
                            </Button>
                          )}
                          {s.is_paused || s.stopped_reason ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy === s.id}
                              onClick={() => void act(s, () => resumeSchedule(s.id), "Resumed")}
                            >
                              <Play size={15} aria-hidden /> Resume
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy === s.id}
                              onClick={() => void act(s, () => pauseSchedule(s.id), "Paused")}
                            >
                              <Pause size={15} aria-hidden /> Pause
                            </Button>
                          )}
                          <Button size="sm" variant="ghost" onClick={() => setEditing(s)}>
                            Edit
                          </Button>
                          <Button size="sm" variant="danger" onClick={() => setToDelete(s)}>
                            Delete
                          </Button>
                        </>
                      )}
                    </td>
                  </tr>
                  {history?.id === s.id && (
                    <tr className="schedule-history">
                      <td colSpan={7}>
                        <RunHistory runs={history.runs} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}

      {editing && <ScheduleDialog existing={editing} onClose={() => setEditing(null)} onSaved={reload} />}
      {newAlert && project && (
        <ScheduleDialog
          kind="alert"
          target={{ type: "sql", projectId: project.id }}
          onClose={() => setNewAlert(false)}
          onSaved={reload}
        />
      )}
      {toDelete && (
        <ConfirmDialog
          title={`Delete ${toDelete.kind}`}
          confirmLabel="Delete"
          onConfirm={() => confirmDelete(toDelete)}
          onCancel={() => setToDelete(null)}
        >
          <p>
            Delete <strong>{toDelete.name}</strong> and its history? Nothing more will be sent.
          </p>
        </ConfirmDialog>
      )}
    </div>
  );
}

function RunHistory({ runs }: { runs: ScheduleRun[] | null }) {
  if (runs === null) return <p className="muted">Loading…</p>;
  if (runs.length === 0) return <p className="muted">It hasn't run yet.</p>;
  return (
    <table className="data-table schedule-runs" aria-label="Run history">
      <thead>
        <tr>
          <th>Time</th>
          <th>Result</th>
          <th>What happened</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.id}>
            <td>
              {when(r.started_at)}
              {r.trigger === "manual" && <span className="muted small"> · by hand</span>}
            </td>
            <td className={r.status === "failed" ? "schedule-failed" : undefined}>
              {r.status === "queued" || r.status === "running" ? (
                <GrowLoader place="inline" label={RUN_LABELS[r.status]} />
              ) : (
                <>
                  {r.status === "failed" ? "Error: " : ""}
                  {RUN_LABELS[r.status]}
                </>
              )}
            </td>
            <td>{r.message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
