/** How an activity log entry reads (Part 18). Pure. */
import type { ActivityEntry } from "../api.ts";

const NOUNS: Record<ActivityEntry["object_type"], string> = {
  project: "the project",
  member: "member",
  connection: "connection",
  saved_query: "saved query",
  dataset: "dataset",
  chart: "chart",
  dashboard: "dashboard",
  share: "link",
  schedule: "schedule",
  palette: "palette",
};

const VERBS: Record<ActivityEntry["action"], string> = {
  created: "created",
  changed: "changed",
  deleted: "deleted",
  shared: "shared",
  revoked: "turned off a link to",
  uploaded: "uploaded into",
  sent: "sent",
  paused: "paused",
  resumed: "resumed",
};

const MEMBER_VERBS: Partial<Record<ActivityEntry["action"], string>> = {
  created: "added",
  changed: "changed the role of",
  deleted: "removed",
};

/** "Sam created chart Revenue"; members: "Sam added Ana as viewer". */
export function describe(e: ActivityEntry): string {
  if (e.object_type === "member") {
    const role = e.detail ? (e.action === "deleted" ? ` (${e.detail})` : ` as ${e.detail}`) : "";
    return `${e.user_name} ${MEMBER_VERBS[e.action] ?? e.action} ${e.object_name}${role}`;
  }
  if (e.object_type === "project") {
    return `${e.user_name} ${e.action} the project${e.detail ? ` (${e.detail})` : ""}`;
  }
  const detail = e.detail ? ` (${e.detail})` : "";
  return `${e.user_name} ${VERBS[e.action]} ${NOUNS[e.object_type]} ${e.object_name}${detail}`;
}
