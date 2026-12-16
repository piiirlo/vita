/** Shared by every API area: request() (JSON, ApiError, the 401 event), errorText(), and the
 * current project that lists and creates are scoped to. Types mirror backend/app/schemas. */

export class ApiError extends Error {
  readonly status: number;
  /** Raw `detail` from the response body (an object for query errors). */
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

/** Pull a readable message out of a FastAPI error body. */
export function errorMessage(body: unknown, status: number): string {
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = (body).detail;
    if (typeof detail === "string") return detail;
    // Query errors: {kind, message, line, column}
    if (typeof detail === "object" && detail !== null && "message" in detail) {
      return String((detail).message);
    }
    // 422 validation errors: [{loc: [...], msg: "..."}]
    if (Array.isArray(detail)) {
      return detail
        .map((d: { loc?: unknown[]; msg?: string }) => {
          const field = d.loc?.slice(1).join(".");
          return field ? `${field}: ${d.msg ?? "invalid"}` : (d.msg ?? "invalid");
        })
        .join("; ");
    }
  }
  return `Request failed (HTTP ${status})`;
}

/** Fired when the API answers 401 (not logged in, or the session expired). */
export const UNAUTHORIZED_EVENT = "vita:unauthorized";

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (response.status === 401 && !path.startsWith("/api/auth/") && !path.startsWith("/api/shared/") && !path.startsWith("/internal/")) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? (body).detail
      : undefined;
    throw new ApiError(response.status, errorMessage(body, response.status), detail);
  }
  return body as T;
}

// ---------- stopping user-DB queries (Part 17) ----------

export const CANCEL_PATH = "/api/query/cancel";

function newRunId(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return `run-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

/** Runs a user-DB query request under a fresh run id. If `signal` aborts while it is in
 * flight (Stop, a newer run, the page or tile going away), the backend is told to cancel it
 * on the database too (pg_cancel_backend / KILL QUERY), not only in the browser. Without a
 * signal there is nothing to stop: no run id is sent. */
export async function cancellable<T>(signal: AbortSignal | undefined, run: (runId: string | null) => Promise<T>): Promise<T> {
  if (!signal || shared) return run(null);
  const runId = newRunId();
  const onAbort = () => {
    // Fire and forget; keepalive lets it leave even while the page unloads.
    void fetch(CANCEL_PATH, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: runId }),
      keepalive: true,
    }).catch(() => undefined);
  };
  signal.addEventListener("abort", onAbort, { once: true });
  try {
    return await run(runId);
  } finally {
    signal.removeEventListener("abort", onAbort);
  }
}

export const json = (data: unknown): string => JSON.stringify(data);
export const seg = encodeURIComponent;

/** A caught error as text, for toasts and error messages. */
export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

// ---------- current project ----------

let currentProject: number | null = null;

/** The project the pages are in (ProjectProvider sets it from the URL; null outside one,
 * e.g. the old top-level pages). Lists then ask only for its items, and new items go in it. */
export function setCurrentProject(id: number | null) {
  currentProject = id;
}
export const getCurrentProject = () => currentProject;

/** Adds `project_id=` to a list URL when in a project. */
export function withProject(path: string): string {
  if (currentProject === null) return path;
  return `${path}${path.includes("?") ? "&" : "?"}project_id=${currentProject}`;
}

/** Adds `project_id` to a create payload when in a project. */
export function inProject<T extends object>(input: T): T & { project_id?: number } {
  return currentProject === null ? input : { ...input, project_id: currentProject };
}

// ---------- share links (Part 18) ----------
//
// While a shared dashboard is open (/s/<token>), its data comes through /api/shared/<token>:
// charts and datasets from the link's own bundle, chart data / filter values / time extents
// from the link's endpoints. Nobody may be logged in, so a 401 there doesn't send anyone to
// the login page, and queries are never cancelled (that endpoint needs a login).
// The scheduler's chart pictures (/render/<token>, Part 19) use the same mode with another
// `base`: /internal/render/session/<key>.

type SharedItems = {
  token: string;
  dashboard: unknown;
  charts: Map<number, unknown>;
  datasets: Map<number, unknown>;
  /** Where the data endpoints are (default `/api/shared/<token>`). */
  base?: string;
};
let shared: SharedItems | null = null;

export function setSharedItems(items: SharedItems | null): void {
  shared = items;
}

/** The token of the shared dashboard being shown, or null. */
export const getShareToken = (): string | null => shared?.token ?? null;

/** An item of the open shared dashboard (instead of asking the API). */
export function sharedItem<T>(kind: "charts" | "datasets", id: number): T | undefined {
  return shared?.[kind].get(id) as T | undefined;
}

export function sharedDashboard<T>(id: number): T | undefined {
  const d = shared?.dashboard as { id?: number } | undefined;
  return d?.id === id ? (d as T) : undefined;
}

/** `/api/shared/<token><rest>` (or the render session's) while a link is open, else `normal`. */
export function sharedPath(rest: string, normal: string): string {
  if (!shared) return normal;
  return `${shared.base ?? `/api/shared/${encodeURIComponent(shared.token)}`}${rest}`;
}
