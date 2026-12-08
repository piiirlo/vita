import { useState, type FormEvent } from "react";
import { changePassword, type CurrentUser } from "../api.ts";
import { errorText } from "../datasets/format.ts";
import { useAuth } from "./auth.ts";

const MIN_LENGTH = 8;

/** A temporary password (a new user, or reset by an admin): nothing else works until the
 * user chooses their own (the backend answers 403 everywhere but /api/auth). */
export default function ForcePasswordChange({ user }: { user: CurrentUser }) {
  const { loggedIn, logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (next.length < MIN_LENGTH) return setError(`The new password must be at least ${MIN_LENGTH} characters long.`);
    if (next !== repeat) return setError("The new passwords don't match.");
    setBusy(true);
    setError(null);
    try {
      await changePassword(current, next);
      loggedIn({ ...user, must_change_password: false });
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <main className="force-password">
      <form onSubmit={(e) => void submit(e)} aria-labelledby="force-password-title">
        <h1 id="force-password-title" className="m-0 text-2xl">
          Choose your password
        </h1>
        <p className="muted m-0">
          Welcome, {user.name || user.username}. You logged in with a temporary password: choose your own to continue.
        </p>
        <label>
          Temporary password
          <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} autoFocus />
        </label>
        <label>
          New password
          <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          <span className="muted small">At least {MIN_LENGTH} characters.</span>
        </label>
        <label>
          Repeat new password
          <input type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />
        </label>
        {error && (
          <p className="alert alert-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={busy || !current || !next}>
          {busy ? "Saving…" : "Save and continue"}
        </button>
        <button type="button" className="ghost" onClick={() => void logout()}>
          Log out
        </button>
      </form>
    </main>
  );
}
