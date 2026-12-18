/** Part 19: scheduled reports and alerts (types mirror backend/app/schemas/schedules.py). */

import type { SavedChart } from "./charts.ts";
import type { EffectivePalette } from "../charts/palette.ts";
import type { Dashboard } from "./dashboards.ts";
import type { Dataset } from "./datasets.ts";
import { json, request, setSharedItems, withProject } from "./http.ts";

export type ScheduleKind = "report" | "alert";
export type Frequency = "every" | "daily" | "weekly" | "monthly";
export type AlertCondition = "above" | "below" | "change";

/** A report's email: values, table previews and chart images; the dashboard as a PDF; or
 * the data only (CSV files). */
export type ReportFormat = "images" | "pdf" | "csv";

export type Recipient = { id: number; name: string; email: string | null };

export type ScheduleRun = {
  id: number;
  trigger: "schedule" | "manual";
  /** queued: "Send now", waiting for the scheduler (it sends within seconds). */
  status: "queued" | "running" | "sent" | "failed" | "checked";
  message: string | null;
  value: number | null;
  recipients: number;
  started_at: string;
  finished_at: string | null;
};

/** What the form sends (create and edit). */
export type ScheduleInput = {
  kind: ScheduleKind;
  name: string;
  dashboard_id: number | null;
  chart_id: number | null;
  connection_id: number | null;
  sql: string | null;
  project_id: number | null;
  recipient_user_ids: number[];
  recipient_emails: string[];
  frequency: Frequency;
  every_minutes: number | null;
  time_of_day: string;
  weekdays: number[];
  day_of_month: number | null;
  timezone: string;
  include_csv: boolean;
  format: ReportFormat;
  condition: AlertCondition;
  threshold: number;
  notify_back_to_normal: boolean;
  cooldown_minutes: number;
};

export type Schedule = Omit<ScheduleInput, "project_id"> & {
  id: number;
  project_id: number;
  target_name: string;
  recipients: Recipient[];
  schedule_text: string;
  is_paused: boolean;
  stopped_reason: string | null;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run: ScheduleRun | null;
  alert_state: "normal" | "triggered";
  last_value: number | null;
  owner_name: string | null;
  created_at: string;
  can_edit: boolean;
};

export const listSchedules = (filter: { dashboard_id?: number; chart_id?: number } = {}) => {
  const params = new URLSearchParams();
  if (filter.dashboard_id) params.set("dashboard_id", String(filter.dashboard_id));
  if (filter.chart_id) params.set("chart_id", String(filter.chart_id));
  const query = params.toString();
  return request<Schedule[]>(withProject(`/api/schedules${query ? `?${query}` : ""}`));
};

export const listRecipients = (projectId: number) =>
  request<Recipient[]>(`/api/schedules/recipients?project_id=${projectId}`);

export const createSchedule = (input: ScheduleInput) =>
  request<Schedule>("/api/schedules", { method: "POST", body: json(input) });

export const updateSchedule = (id: number, input: ScheduleInput) =>
  request<Schedule>(`/api/schedules/${id}`, { method: "PUT", body: json(input) });

export const deleteSchedule = (id: number) => request<void>(`/api/schedules/${id}`, { method: "DELETE" });

export const pauseSchedule = (id: number) => request<Schedule>(`/api/schedules/${id}/pause`, { method: "POST" });

export const resumeSchedule = (id: number) => request<Schedule>(`/api/schedules/${id}/resume`, { method: "POST" });

/** "Send now" (an alert: "Check now", it emails only if it triggers). */
/** Queues a run ("Send now" / "Check now"): the scheduler picks it up within seconds. */
export const runSchedule = (id: number) => request<ScheduleRun>(`/api/schedules/${id}/run`, { method: "POST" });

export const listScheduleRuns = (id: number) => request<ScheduleRun[]>(`/api/schedules/${id}/runs`);

// ---------- email (admin settings) ----------

export type EmailStatus = {
  configured: boolean;
  host: string | null;
  port: number;
  user: string | null;
  from_address: string | null;
  tls: string;
  has_password: boolean;
};

export const getEmailStatus = () => request<EmailStatus>("/api/settings/email");

export const sendTestEmail = (to: string | null) =>
  request<{ to: string }>("/api/settings/email/test", { method: "POST", body: json({ to }) });

// ---------- the scheduler's chart pictures (Part 19 round 2) ----------

export type RenderBundle = {
  key: string;
  mode: "images" | "pdf";
  chart_ids: number[];
  charts: SavedChart[];
  datasets: Dataset[];
  dashboard: Dashboard | null;
  /** The colors to draw with (the dashboard's, else the project's palette). */
  palette?: EffectivePalette | null;
};

const renderOpens = new Map<string, Promise<RenderBundle>>();

/** Opens a render token (once; only the scheduler's headless browser can: its calls to
 * /internal/render get the internal key on the way). From then on the API serves that run's
 * charts and data through the session (share mode with another base; `closeShared` ends it). */
export async function openRender(token: string): Promise<RenderBundle> {
  // The token opens once: a second call (React's dev double effects) reuses the first.
  let opening = renderOpens.get(token);
  if (!opening) {
    opening = request<RenderBundle>(`/internal/render/${encodeURIComponent(token)}/open`, { method: "POST" });
    renderOpens.set(token, opening);
  }
  const bundle = await opening;
  setSharedItems({
    token: bundle.key,
    base: `/internal/render/session/${encodeURIComponent(bundle.key)}`,
    dashboard: bundle.dashboard,
    charts: new Map(bundle.charts.map((c) => [c.id, c])),
    datasets: new Map(bundle.datasets.map((d) => [d.id, d])),
  });
  return bundle;
}
