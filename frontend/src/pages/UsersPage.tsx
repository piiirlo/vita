import { KeyRound, Pencil, UserPlus } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import {
  createUser,
  getEmailStatus,
  getSettings,
  listUsers,
  resetUserPassword,
  sendTestEmail,
  updateSettings,
  updateUser,
  type AppSettings,
  type EmailStatus,
  type UserAccount,
} from "../api.ts";
import { useAuth } from "../auth/auth.ts";
import { toast } from "../components/toast.ts";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { Button } from "../components/ui/button.tsx";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";
import { SkeletonLines } from "../components/ui/skeleton.tsx";
import { usePageTitle } from "../components/usePageTitle.ts";
import { errorText } from "../datasets/format.ts";
import PageHeader from "../shell/PageHeader.tsx";

const MIN_PASSWORD = 8;

type Dialog = { kind: "new" } | { kind: "edit"; user: UserAccount } | { kind: "reset"; user: UserAccount } | null;

/** Admins (Part 18): create users with a temporary password, edit, disable, reset passwords. */
export default function UsersPage() {
  usePageTitle("Users");
  const auth = useAuth();
  const me = auth.state.status === "authenticated" ? auth.state.user : null;
  const [users, setUsers] = useState<UserAccount[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog>(null);

  const load = useCallback(() => {
    listUsers()
      .then(setUsers)
      .catch((err: unknown) => setError(errorText(err)));
  }, []);
  useEffect(load, [load]);

  // ?edit=<id>: open that user's form (the schedule dialog's "Add email" link).
  const [search, setSearch] = useSearchParams();
  const editId = Number(search.get("edit")) || null;
  useEffect(() => {
    if (editId === null || users === null) return;
    const user = users.find((u) => u.id === editId);
    if (user) setDialog({ kind: "edit", user });
    setSearch((s) => {
      s.delete("edit");
      return s;
    }, { replace: true });
  }, [editId, users, setSearch]);

  async function toggleDisabled(user: UserAccount) {
    try {
      await updateUser(user.id, { name: user.name, email: user.email, is_admin: user.is_admin, is_disabled: !user.is_disabled });
      toast.success(user.is_disabled ? `${user.name} can log in again` : `${user.name} is disabled and was logged out`);
      load();
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  if (me && !me.is_admin) return <ErrorAlert>Only an admin can manage users.</ErrorAlert>;

  return (
    <div>
      <PageHeader
        title="Users"
        eyebrow="Workspace"
        actions={
          <button type="button" className="primary pill magnetic" onClick={() => setDialog({ kind: "new" })}>
            <UserPlus size={16} aria-hidden />
            New user
          </button>
        }
      />
      <SettingsCard />
      {error && <ErrorAlert>{error}</ErrorAlert>}
      {!users && !error && <SkeletonLines lines={4} label="Loading users…" className="max-w-xl" />}
      {users && (
        <div className="card">
          <table className="users-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Projects</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="stagger-item">
                  <td>
                    <strong>{u.name}</strong>
                  </td>
                  <td>{u.email ?? <span className="muted">{u.username}</span>}</td>
                  <td>{u.is_admin ? <span className="role-tag">Admin</span> : "User"}</td>
                  <td className="tabular-nums">{u.project_count}</td>
                  <td>
                    {u.is_disabled ? "Disabled" : u.must_change_password ? "Temporary password" : "Active"}
                  </td>
                  <td>
                    <div className="users-actions">
                      <button type="button" className="ghost small" onClick={() => setDialog({ kind: "edit", user: u })} aria-label={`Edit ${u.name}`}>
                        <Pencil size={15} aria-hidden /> Edit
                      </button>
                      {u.id !== me?.id && (
                        <>
                          <button type="button" className="ghost small" onClick={() => setDialog({ kind: "reset", user: u })} aria-label={`Reset the password of ${u.name}`}>
                            <KeyRound size={15} aria-hidden /> Reset password
                          </button>
                          <button type="button" className="ghost small" onClick={() => void toggleDisabled(u)}>
                            {u.is_disabled ? "Enable" : "Disable"}
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {dialog?.kind === "new" && (
        <UserDialog
          onClose={() => setDialog(null)}
          onSaved={(name) => {
            toast.success(`${name} can now log in with the temporary password`);
            setDialog(null);
            load();
          }}
        />
      )}
      {dialog?.kind === "edit" && (
        <UserDialog
          user={dialog.user}
          self={dialog.user.id === me?.id}
          onClose={() => setDialog(null)}
          onSaved={() => {
            toast.success("User saved");
            setDialog(null);
            load();
          }}
        />
      )}
      {dialog?.kind === "reset" && (
        <ResetDialog
          user={dialog.user}
          onClose={() => setDialog(null)}
          onSaved={() => {
            toast.success(`${dialog.user.name} must choose a new password at the next login`);
            setDialog(null);
            load();
          }}
        />
      )}
    </div>
  );
}

function UserDialog({ user, self = false, onClose, onSaved }: { user?: UserAccount; self?: boolean; onClose(): void; onSaved(name: string): void }) {
  const [name, setName] = useState(user?.name ?? "");
  const [email, setEmail] = useState(user?.email ?? "");
  const [password, setPassword] = useState("");
  const [isAdmin, setIsAdmin] = useState(user?.is_admin ?? false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!user && password.length < MIN_PASSWORD) {
      setError(`The temporary password must be at least ${MIN_PASSWORD} characters long.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (user) {
        await updateUser(user.id, { name: name.trim(), email: email.trim() || null, is_admin: isAdmin, is_disabled: user.is_disabled });
      } else {
        await createUser({ name: name.trim(), email: email.trim(), password, is_admin: isAdmin });
      }
      onSaved(name.trim());
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={user ? `Edit ${user.name}` : "New user"} onClose={onClose} onSubmit={(e) => void submit(e)}>
      <label>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} autoFocus required maxLength={100} />
      </label>
      <label>
        Email
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required={!user || user.email !== null} maxLength={255} />
        {!user && <span className="muted small">They log in with this email.</span>}
      </label>
      {!user && (
        <label>
          Temporary password
          <input type="text" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
          <span className="muted small">At least {MIN_PASSWORD} characters. They choose their own at the first login.</span>
        </label>
      )}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={isAdmin} disabled={self} onChange={(e) => setIsAdmin(e.target.checked)} />
        Admin: manages users and sees every project
      </label>
      {error && (
        <p className="alert alert-error" role="alert">
          {error}
        </p>
      )}
      <ModalActions>
        <button type="button" onClick={onClose}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || !name.trim() || (!user && !email.trim())}>
          {busy ? "Saving…" : user ? "Save" : "Create user"}
        </button>
      </ModalActions>
    </Modal>
  );
}

function ResetDialog({ user, onClose, onSaved }: { user: UserAccount; onClose(): void; onSaved(): void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (password.length < MIN_PASSWORD) {
      setError(`The temporary password must be at least ${MIN_PASSWORD} characters long.`);
      return;
    }
    setBusy(true);
    try {
      await resetUserPassword(user.id, password);
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={`Reset the password of ${user.name}`} onClose={onClose} onSubmit={(e) => void submit(e)}>
      <p className="muted">They are logged out and must choose a new password when they log in with this one.</p>
      <label>
        Temporary password
        <input type="text" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
      </label>
      {error && (
        <p className="alert alert-error" role="alert">
          {error}
        </p>
      )}
      <ModalActions>
        <button type="button" onClick={onClose}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || !password}>
          {busy ? "Saving…" : "Reset password"}
        </button>
      </ModalActions>
    </Modal>
  );
}

/** Admin settings (Part 18): who may create projects, and whether share links may be
 * public. Each change is saved at once. */
function SettingsCard() {
  const [settings, setSettings] = useState<AppSettings | null>(null);

  useEffect(() => {
    getSettings()
      .then(setSettings)
      .catch((err: unknown) => toast.error(errorText(err)));
  }, []);

  async function change(changes: Partial<AppSettings>) {
    try {
      setSettings(await updateSettings(changes));
      toast.success("Setting saved");
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  if (!settings) return null;
  return (
    <section className="settings-card" aria-label="Settings">
      <div className="settings-row">
        <label htmlFor="setting-project-creation">
          <strong>Who can create projects</strong>
        </label>
        <select
          id="setting-project-creation"
          value={settings.project_creation}
          onChange={(e) => void change({ project_creation: e.target.value as AppSettings["project_creation"] })}
        >
          <option value="admins">Admins only</option>
          <option value="everyone">Everyone</option>
        </select>
      </div>
      <div className="settings-row">
        <label htmlFor="setting-public-links">
          <strong>Public share links</strong>
          <br />
          <small className="muted">Dashboards shared with anyone who has the link, no login. Turning this off stops every public link at once.</small>
        </label>
        <input
          id="setting-public-links"
          type="checkbox"
          checked={settings.public_links}
          onChange={(e) => void change({ public_links: e.target.checked })}
        />
      </div>
      <div className="settings-row">
        <label htmlFor="setting-outside-emails">
          <strong>Allow sending to outside emails</strong>
          <br />
          <small className="muted">Reports and alerts may go to addresses that aren't Vita users. Turning this off leaves them out of the next sends.</small>
        </label>
        <input
          id="setting-outside-emails"
          type="checkbox"
          checked={settings.outside_emails}
          onChange={(e) => void change({ outside_emails: e.target.checked })}
        />
      </div>
      <EmailSettings />
    </section>
  );
}

/** Email (Part 19): whether SMTP is set up in .env (never the password), and a test email. */
function EmailSettings() {
  const [status, setStatus] = useState<EmailStatus | null>(null);
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getEmailStatus()
      .then(setStatus)
      .catch((err: unknown) => setError(errorText(err)));
  }, []);

  async function test() {
    setBusy(true);
    setError(null);
    try {
      const sent = await sendTestEmail(to.trim() || null);
      toast.success(`Test email sent to ${sent.to}`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settings-row settings-email">
      <div>
        <strong>Email</strong>
        <br />
        {status === null ? (
          <small className="muted">Checking…</small>
        ) : status.configured ? (
          <small className="muted">
            Set up: {status.host}:{status.port} ({status.tls === "none" ? "no TLS" : status.tls}), from {status.from_address}
            {status.user ? `, login ${status.user}${status.has_password ? " with a password" : ""}` : ", no login"}.
          </small>
        ) : (
          <small className="muted">Not set up: add SMTP_HOST and SMTP_FROM to .env and restart. Reports and alerts can&apos;t be sent.</small>
        )}
        {error && <ErrorAlert>{error}</ErrorAlert>}
      </div>
      <div className="settings-email-test">
        <input
          type="email"
          aria-label="Send the test to"
          placeholder="Your address"
          value={to}
          onChange={(e) => setTo(e.target.value)}
        />
        <Button size="sm" onClick={() => void test()} disabled={busy || !status?.configured}>
          {busy ? "Sending…" : "Send test email"}
        </Button>
      </div>
    </div>
  );
}
