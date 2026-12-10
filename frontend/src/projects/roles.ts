/** The user's role where they are (Part 18), to hide what the role can't use. The backend
 * enforces every rule anyway: this only keeps the UI honest. */
import { useContext } from "react";
import type { ProjectRole } from "../api.ts";
import { getShareToken } from "../api.ts";
import { AuthContext } from "../auth/auth.ts";
import { useProject } from "./projectContext.ts";

const RANK: Record<ProjectRole, number> = { viewer: 1, editor: 2, owner: 3 };

export function atLeast(role: ProjectRole | null, need: ProjectRole): boolean {
  return role !== null && RANK[role] >= RANK[need];
}

/** The role in the current project (null while it loads). Outside a project the pages show
 * the items of every project the user can see: an admin is an owner, others edit what the
 * backend lets them. A project without a role (older responses) counts as owned. */
export function useRole(): ProjectRole | null {
  const viaLink = getShareToken() !== null; // a shared dashboard is read-only (Part 18)
  const project = useProject();
  const auth = useContext(AuthContext);
  const user = auth?.state.status === "authenticated" ? auth.state.user : null;
  if (viaLink) return "viewer";
  if (!project) return user && !user.is_admin ? "editor" : "owner";
  if (!project.project) return null;
  return project.project.role ?? "owner";
}

/** The current user is an admin (also true without a login context, as in page tests). */
export function useIsAdmin(): boolean {
  const auth = useContext(AuthContext);
  return auth?.state.status !== "authenticated" || auth.state.user.is_admin !== false;
}
