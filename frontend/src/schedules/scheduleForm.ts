/** The schedule form (Part 19): defaults, editing an existing one, checks. Pure. */
import type { ReportFormat, Schedule, ScheduleInput, ScheduleKind, ScheduleRun } from "../api/schedules.ts";

/** What a schedule reads: a dashboard, a chart, or (alerts) SQL on a connection. */
export type ScheduleTarget =
  | { type: "dashboard"; id: number; name: string; projectId: number }
  | { type: "chart"; id: number; name: string; projectId: number }
  | { type: "sql"; projectId: number };

/** How often an alert can check, in minutes. */
export const EVERY_OPTIONS: { minutes: number; label: string }[] = [
  { minutes: 15, label: "Every 15 minutes" },
  { minutes: 30, label: "Every 30 minutes" },
  { minutes: 60, label: "Every hour" },
  { minutes: 180, label: "Every 3 hours" },
  { minutes: 360, label: "Every 6 hours" },
  { minutes: 720, label: "Every 12 hours" },
];

/** What a report's email holds. "PDF" only for dashboards. */
export const REPORT_FORMATS: { value: ReportFormat; label: string; hint: string }[] = [
  { value: "images", label: "Images in the email", hint: "numbers, table previews and chart pictures" },
  { value: "pdf", label: "PDF of the dashboard", hint: "the whole dashboard, attached" },
  { value: "csv", label: "Data only (CSV)", hint: "a CSV file per chart" },
];

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** The browser's timezone ("Africa/Casablanca"), the default of a new schedule. */
export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function newSchedule(kind: ScheduleKind, target: ScheduleTarget, me: number | null, timezone = browserTimezone()): ScheduleInput {
  const name = target.type === "sql" ? "New alert" : kind === "alert" ? `${target.name} alert` : target.name;
  return {
    kind,
    name,
    dashboard_id: target.type === "dashboard" ? target.id : null,
    chart_id: target.type === "chart" ? target.id : null,
    connection_id: null,
    sql: target.type === "sql" ? "SELECT COUNT(*) FROM " : null,
    project_id: target.projectId,
    recipient_user_ids: me === null ? [] : [me],
    recipient_emails: [],
    frequency: kind === "alert" ? "every" : "weekly",
    every_minutes: kind === "alert" ? 60 : null,
    time_of_day: "08:00",
    weekdays: [1],
    day_of_month: 1,
    timezone,
    include_csv: true,
    format: "images",
    condition: "above",
    threshold: 0,
    notify_back_to_normal: true,
    cooldown_minutes: 60,
  };
}

export function fromSchedule(s: Schedule): ScheduleInput {
  return {
    kind: s.kind,
    name: s.name,
    dashboard_id: s.dashboard_id,
    chart_id: s.chart_id,
    connection_id: s.connection_id,
    sql: s.sql,
    project_id: s.project_id,
    recipient_user_ids: s.recipient_user_ids,
    recipient_emails: s.recipient_emails,
    frequency: s.frequency,
    every_minutes: s.every_minutes,
    time_of_day: s.time_of_day,
    weekdays: s.weekdays.length ? s.weekdays : [1],
    day_of_month: s.day_of_month ?? 1,
    timezone: s.timezone,
    include_csv: s.include_csv,
    format: s.format,
    condition: s.condition,
    threshold: s.threshold,
    notify_back_to_normal: s.notify_back_to_normal,
    cooldown_minutes: s.cooldown_minutes,
  };
}

/** "a@x.com, b@y.org; c@z.net" → the addresses, lowercased, without repeats. */
export function parseEmails(text: string): string[] {
  const all = text
    .split(/[\s,;]+/)
    .map((e) => e.trim().toLowerCase())
    .filter(Boolean);
  return [...new Set(all)];
}

const EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

/** What the server would refuse, said first in the form. null = fine. */
export function formProblem(input: ScheduleInput): string | null {
  if (!input.name.trim()) return "Give it a name.";
  if (input.kind === "alert" && input.dashboard_id === null && input.chart_id === null) {
    if (input.connection_id === null) return "Pick a connection for the SQL.";
    if (!input.sql?.trim()) return "Write the SQL that returns the number.";
  }
  if (input.recipient_user_ids.length === 0 && input.recipient_emails.length === 0) return "Add at least one recipient.";
  const bad = input.recipient_emails.filter((e) => !EMAIL.test(e));
  if (bad.length) return `Not an email address: ${bad.join(", ")}`;
  if (input.frequency === "weekly" && input.weekdays.length === 0) return "Pick at least one day of the week.";
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(input.time_of_day)) return "Pick a time.";
  if (input.kind === "alert" && !Number.isFinite(input.threshold)) return "The threshold must be a number.";
  return null;
}

/** What the server stores for the chosen frequency (other fields cleared). */
export function toPayload(input: ScheduleInput): ScheduleInput {
  const sql = input.dashboard_id === null && input.chart_id === null;
  return {
    ...input,
    name: input.name.trim(),
    connection_id: sql ? input.connection_id : null,
    sql: sql ? input.sql : null,
    every_minutes: input.frequency === "every" ? (input.every_minutes ?? 60) : null,
    weekdays: input.frequency === "weekly" ? [...new Set(input.weekdays)].sort((a, b) => a - b) : [],
    day_of_month: input.frequency === "monthly" ? (input.day_of_month ?? 1) : null,
  };
}

/** "Active" / "Paused" / "Stopped" (+ why) for the list. */
export function statusOf(s: Schedule): { label: string; tone: "ok" | "muted" | "danger" } {
  if (s.stopped_reason) return { label: "Stopped", tone: "danger" };
  if (s.is_paused) return { label: "Paused", tone: "muted" };
  if (s.kind === "alert" && s.alert_state === "triggered") return { label: "Triggered", tone: "danger" };
  return { label: "Active", tone: "ok" };
}

export const RUN_LABELS: Record<ScheduleRun["status"], string> = {
  queued: "Queued",
  running: "Running",
  sent: "Sent",
  failed: "Failed",
  checked: "Checked",
};

export function conditionText(s: Pick<ScheduleInput, "condition" | "threshold">): string {
  if (s.condition === "above") return `above ${s.threshold}`;
  if (s.condition === "below") return `below ${s.threshold}`;
  return `changes by more than ${s.threshold}%`;
}
