import { useEffect, useState } from "react";
import { errorText, listActivity, type ActivityEntry } from "../api.ts";
import { describe } from "./activity.ts";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { Button } from "../components/ui/button.tsx";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** A project's activity log (Part 18): who created, changed or deleted what, and when.
 * Owners and admins only (the backend says 403 to anyone else). */
export default function ActivityPanel({ projectId }: { projectId: number }) {
  const [entries, setEntries] = useState<ActivityEntry[] | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listActivity(projectId)
      .then((page) => {
        if (cancelled) return;
        setEntries(page);
        setMore(page.length === 50);
      })
      .catch((err: unknown) => !cancelled && setError(errorText(err)));
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  async function loadMore() {
    const last = entries?.at(-1);
    if (!last) return;
    try {
      const page = await listActivity(projectId, last.id);
      setEntries((e) => [...(e ?? []), ...page]);
      setMore(page.length === 50);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <section className="members-panel" aria-labelledby="activity-title">
      <div className="project-section">
        <h2 id="activity-title">Activity</h2>
      </div>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      {entries && entries.length === 0 && <p className="muted">Nothing has happened here yet.</p>}
      {entries && entries.length > 0 && (
        <ul className="activity-list">
          {entries.map((e) => (
            <li key={e.id} className="activity-row">
              <span className="activity-text">{describe(e)}</span>
              <time className="muted" dateTime={e.created_at}>
                {when(e.created_at)}
              </time>
            </li>
          ))}
        </ul>
      )}
      {more && (
        <Button size="sm" variant="ghost" onClick={() => void loadMore()}>
          Show older
        </Button>
      )}
    </section>
  );
}
