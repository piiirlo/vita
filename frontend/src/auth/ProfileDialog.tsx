import { useState, type FormEvent } from "react";
import { updateMe } from "../api.ts";
import { toast } from "../components/toast.ts";
import { Modal, ModalActions } from "../components/ui/dialog.tsx";
import { errorText } from "../datasets/format.ts";
import { useAuth } from "./auth.ts";

/** Users change their own name (Part 18); email and role are the admin's. */
export default function ProfileDialog({ onClose }: { onClose(): void }) {
  const { state, loggedIn } = useAuth();
  const user = state.status === "authenticated" ? state.user : null;
  const [name, setName] = useState(user?.name ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      loggedIn(await updateMe(name.trim()));
      toast.success("Name saved");
      onClose();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Modal title="Your name" onClose={onClose} onSubmit={(e) => void submit(e)}>
      <label>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} autoFocus maxLength={100} />
      </label>
      {user?.email && <p className="muted small m-0">Email: {user.email} (an admin can change it)</p>}
      {error && (
        <p className="alert alert-error" role="alert">
          {error}
        </p>
      )}
      <ModalActions>
        <button type="button" onClick={onClose}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || !name.trim()}>
          {busy ? "Saving…" : "Save"}
        </button>
      </ModalActions>
    </Modal>
  );
}
