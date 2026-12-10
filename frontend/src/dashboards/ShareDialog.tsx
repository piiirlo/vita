import { Copy, Globe, Link2, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import {
  createShare,
  errorText,
  getSettings,
  listShares,
  revokeShare,
  shareUrl,
  type DashboardShare,
} from "../api.ts";
import { toast } from "../components/toast.ts";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { Button } from "../components/ui/button.tsx";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function status(s: DashboardShare): string {
  if (s.revoked_at) return `Turned off ${shortDate(s.revoked_at)}`;
  if (s.expires_at && new Date(s.expires_at) <= new Date()) return `Expired ${shortDate(s.expires_at)}`;
  if (!s.active) return "Off: public links are turned off by an admin";
  return s.expires_at ? `Until ${shortDate(s.expires_at)}` : "No expiry";
}

/** Share a dashboard by link (Part 18): read-only; members of the project by default, anyone
 * with the link when public (only if an admin allows public links); an optional expiry date;
 * links can be turned off. */
export default function ShareDialog({ dashboardId, onClose }: { dashboardId: number; onClose(): void }) {
  const [shares, setShares] = useState<DashboardShare[] | null>(null);
  const [publicAllowed, setPublicAllowed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isPublic, setIsPublic] = useState(false);
  const [expires, setExpires] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listShares(dashboardId), getSettings()])
      .then(([s, settings]) => {
        if (cancelled) return;
        setShares(s);
        setPublicAllowed(settings.public_links);
      })
      .catch((err: unknown) => !cancelled && setError(errorText(err)));
    return () => {
      cancelled = true;
    };
  }, [dashboardId]);

  async function copy(token: string) {
    try {
      await navigator.clipboard.writeText(shareUrl(token));
      toast.success("Link copied");
    } catch {
      toast.info(shareUrl(token));
    }
  }

  async function create() {
    setBusy(true);
    try {
      // The end of the chosen day, in the browser's time zone.
      const expiresAt = expires ? new Date(`${expires}T23:59:59`).toISOString() : null;
      const made = await createShare(dashboardId, { is_public: isPublic && publicAllowed, expires_at: expiresAt });
      setShares((s) => [made, ...(s ?? [])]);
      setExpires("");
      await copy(made.token);
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function revoke(share: DashboardShare) {
    try {
      await revokeShare(dashboardId, share.id);
      setShares(await listShares(dashboardId));
      toast.success("Link turned off");
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  const today = new Date().toISOString().slice(0, 10);

  return (
    <Modal title="Share this dashboard" onClose={onClose} wide>
      <p className="muted share-intro">
        A read-only link: people can use the filters and download CSV, nothing else.
      </p>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      <div className="share-new">
        <fieldset className="share-who">
          <legend className="sr-only">Who can open it</legend>
          <label>
            <input type="radio" name="share-who" checked={!isPublic} onChange={() => setIsPublic(false)} />
            <Lock size={15} aria-hidden /> Project members (logged in)
          </label>
          <label title={publicAllowed ? undefined : "An admin has turned public links off"}>
            <input
              type="radio"
              name="share-who"
              checked={isPublic && publicAllowed}
              disabled={!publicAllowed}
              onChange={() => setIsPublic(true)}
            />
            <Globe size={15} aria-hidden /> Anyone with the link{!publicAllowed && " (turned off by an admin)"}
          </label>
        </fieldset>
        <label className="share-expiry">
          Expires (optional)
          <input type="date" min={today} value={expires} onChange={(e) => setExpires(e.target.value)} />
        </label>
        <Button variant="primary" onClick={() => void create()} disabled={busy || shares === null}>
          <Link2 size={16} aria-hidden /> {busy ? "Creating…" : "Create link"}
        </Button>
      </div>

      {shares && shares.length > 0 && (
        <ul className="members-list share-list" aria-label="Links">
          {shares.map((s) => (
            <li key={s.id} className={`member-row${s.active ? "" : " share-off"}`}>
              <span className="member-name">
                <strong>{s.is_public ? "Anyone with the link" : "Project members"}</strong>
                <small className="muted">
                  {status(s)}
                  {s.created_by ? ` · by ${s.created_by}` : ""}
                </small>
              </span>
              {s.active && (
                <>
                  <Button size="sm" variant="ghost" onClick={() => void copy(s.token)} aria-label="Copy link">
                    <Copy size={15} aria-hidden /> Copy
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => void revoke(s)}>
                    Turn off
                  </Button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      <ModalActions>
        <Button onClick={onClose}>Done</Button>
      </ModalActions>
    </Modal>
  );
}
