/** Part 18 round 2: admin settings, dashboard share links, a project's activity log
 * (types mirror backend/app/api/settings.py, shares.py and schemas/projects.py). */

import type { SavedChart } from "./charts.ts";
import type { Dashboard } from "./dashboards.ts";
import type { Dataset } from "./datasets.ts";
import { json, request, setSharedItems } from "./http.ts";
import type { ProjectRole } from "./users.ts";

// ---------- settings ----------

export type AppSettings = {
  project_creation: "admins" | "everyone";
  public_links: boolean;
  /** Reports and alerts may go to addresses outside Vita (Part 19). */
  outside_emails: boolean;
};

export const getSettings = () => request<AppSettings>("/api/settings");

export const updateSettings = (changes: Partial<AppSettings>) =>
  request<AppSettings>("/api/settings", { method: "PUT", body: json(changes) });

// ---------- share links ----------

export type DashboardShare = {
  id: number;
  token: string;
  is_public: boolean;
  expires_at: string | null;
  revoked_at: string | null;
  created_at: string;
  created_by: string | null;
  active: boolean;
};

export const shareUrl = (token: string) => `${window.location.origin}/s/${token}`;

export const listShares = (dashboardId: number) =>
  request<DashboardShare[]>(`/api/dashboards/${dashboardId}/shares`);

export const createShare = (dashboardId: number, input: { is_public: boolean; expires_at: string | null }) =>
  request<DashboardShare>(`/api/dashboards/${dashboardId}/shares`, { method: "POST", body: json(input) });

export const revokeShare = (dashboardId: number, shareId: number) =>
  request<void>(`/api/dashboards/${dashboardId}/shares/${shareId}`, { method: "DELETE" });

export type SharedBundle = {
  dashboard: Dashboard;
  charts: SavedChart[];
  datasets: Dataset[];
  /** The opener's role in the project; null for a public link opened by anyone else. */
  role: ProjectRole | null;
};

/** Opens a link: its dashboard, charts and datasets. From then on the API serves that
 * dashboard's data through the link (`closeShared` ends it). Throws ApiError: 401 members
 * only and not logged in, 404 no such link (or not a member), 410 expired / turned off. */
export async function openShared(token: string): Promise<SharedBundle> {
  const bundle = await request<SharedBundle>(`/api/shared/${encodeURIComponent(token)}`);
  setSharedItems({
    token,
    dashboard: bundle.dashboard,
    charts: new Map(bundle.charts.map((c) => [c.id, c])),
    datasets: new Map(bundle.datasets.map((d) => [d.id, d])),
  });
  return bundle;
}

export const closeShared = () => setSharedItems(null);

// ---------- activity log ----------

export type ActivityEntry = {
  id: number;
  user_id: number | null;
  user_name: string;
  action: "created" | "changed" | "deleted" | "shared" | "revoked" | "uploaded" | "sent" | "paused" | "resumed";
  object_type: "project" | "member" | "connection" | "saved_query" | "dataset" | "chart" | "dashboard" | "share" | "schedule" | "palette";
  object_id: number | null;
  object_name: string;
  detail: string | null;
  created_at: string;
};

export const listActivity = (projectId: number, before?: number) =>
  request<ActivityEntry[]>(`/api/projects/${projectId}/activity?limit=50${before ? `&before=${before}` : ""}`);
