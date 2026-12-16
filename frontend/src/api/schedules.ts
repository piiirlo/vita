/** Part 19: scheduled reports and alerts (types mirror backend/app/schemas/schedules.py). */

import { json, request, withProject } from "./http.ts";

export type ScheduleKind = "report" | "alert";
export type Frequency = "every" | "daily" | "weekly" | "monthly";
export type AlertCondition = "above" | "below" | "change";

export type Recipient = { id: number; name: string; email: string | null };

export type ScheduleRun = {
  id: number;
  trigger: "schedule" | "manual";
  status: "running" | "sent" | "failed" | "checked";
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
