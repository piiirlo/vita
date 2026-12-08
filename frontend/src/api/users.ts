/** Users and project members (Part 18): /api/users (admins) and /api/projects/{id}/members
 * (types mirror backend/app/api/users.py and backend/app/schemas/projects.py). */

import { json, request } from "./http.ts";

export type ProjectRole = "viewer" | "editor" | "owner";

export const ROLE_LABELS: Record<ProjectRole, string> = { viewer: "Viewer", editor: "Editor", owner: "Owner" };

export const ROLE_HINTS: Record<ProjectRole, string> = {
  viewer: "Opens dashboards, uses filters, exports CSV",
  editor: "Queries, datasets, charts and dashboards",
  owner: "Editor, plus members, connections and deleting the project",
};

// ---------- users (admins only) ----------

export type UserAccount = {
  id: number;
  username: string;
  name: string;
  email: string | null;
  is_admin: boolean;
  is_disabled: boolean;
  must_change_password: boolean;
  project_count: number;
  created_at: string;
};

export type NewUser = { name: string; email: string; password: string; is_admin: boolean };
export type UserChanges = { name: string; email: string | null; is_admin: boolean; is_disabled: boolean };

export const listUsers = () => request<UserAccount[]>("/api/users");

export const createUser = (user: NewUser) => request<UserAccount>("/api/users", { method: "POST", body: json(user) });

export const updateUser = (id: number, changes: UserChanges) =>
  request<UserAccount>(`/api/users/${id}`, { method: "PUT", body: json(changes) });

/** A new temporary password: the user is logged out and must choose their own. */
export const resetUserPassword = (id: number, password: string) =>
  request<UserAccount>(`/api/users/${id}/password`, { method: "POST", body: json({ password }) });

// ---------- project members ----------

export type ProjectMember = {
  user_id: number;
  name: string;
  email: string | null;
  username: string;
  role: ProjectRole;
  is_disabled: boolean;
};

export type MemberCandidate = { user_id: number; name: string; email: string | null; username: string };

export const listMembers = (projectId: number) => request<ProjectMember[]>(`/api/projects/${projectId}/members`);

export const memberCandidates = (projectId: number) =>
  request<MemberCandidate[]>(`/api/projects/${projectId}/members/candidates`);

/** Add a person with a role, or change their role. Returns the members. */
export const setMember = (projectId: number, userId: number, role: ProjectRole) =>
  request<ProjectMember[]>(`/api/projects/${projectId}/members/${userId}`, { method: "PUT", body: json({ role }) });

export const removeMember = (projectId: number, userId: number) =>
  request<ProjectMember[]>(`/api/projects/${projectId}/members/${userId}`, { method: "DELETE" });
