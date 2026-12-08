import { UserPlus, X } from "lucide-react";
import { useEffect, useState } from "react";
import {
  listMembers,
  memberCandidates,
  removeMember,
  ROLE_HINTS,
  ROLE_LABELS,
  setMember,
  type MemberCandidate,
  type ProjectMember,
  type ProjectRole,
} from "../api.ts";
import { toast } from "../components/toast.ts";
import { ErrorAlert } from "../components/ui/alert.tsx";
import { errorText } from "../datasets/format.ts";

const ROLES: ProjectRole[] = ["viewer", "editor", "owner"];

function RoleSelect({ value, onChange, label }: { value: ProjectRole; onChange(role: ProjectRole): void; label: string }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as ProjectRole)}>
      {ROLES.map((r) => (
        <option key={r} value={r} title={ROLE_HINTS[r]}>
          {ROLE_LABELS[r]}
        </option>
      ))}
    </select>
  );
}

/** Who is in the project and their fixed role (Part 18). Owners pick a person and a role;
 * a role changes or a member goes in one click. */
export default function MembersPanel({ projectId }: { projectId: number }) {
  const [members, setMembers] = useState<ProjectMember[] | null>(null);
  const [candidates, setCandidates] = useState<MemberCandidate[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [person, setPerson] = useState("");
  const [role, setRole] = useState<ProjectRole>("viewer");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listMembers(projectId), memberCandidates(projectId)])
      .then(([m, c]) => {
        if (cancelled) return;
        setMembers(m);
        setCandidates(c);
      })
      .catch((err: unknown) => !cancelled && setError(errorText(err)));
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  async function run(action: () => Promise<ProjectMember[]>, done: string) {
    try {
      setMembers(await action());
      setVersion((v) => v + 1); // the candidates change too
      toast.success(done);
    } catch (err) {
      toast.error(errorText(err));
    }
  }

  const name = (m: { name: string; email: string | null; username: string }) => m.name || m.email || m.username;

  return (
    <section className="members-panel" aria-labelledby="members-title">
      <div className="project-section">
        <h2 id="members-title">Members</h2>
      </div>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      {members && (
        <ul className="members-list">
          {members.map((m) => (
            <li key={m.user_id} className="member-row">
              <span className="member-name">
                <strong>{name(m)}</strong>
                {m.email && m.email !== m.name && <small className="muted">{m.email}</small>}
                {m.is_disabled && <span className="role-tag">disabled</span>}
              </span>
              <RoleSelect
                label={`Role of ${name(m)}`}
                value={m.role}
                onChange={(r) => void run(() => setMember(projectId, m.user_id, r), `${name(m)} is now ${ROLE_LABELS[r]}`)}
              />
              <button
                type="button"
                className="icon"
                aria-label={`Remove ${name(m)}`}
                title="Remove from the project"
                onClick={() => void run(() => removeMember(projectId, m.user_id), `${name(m)} was removed`)}
              >
                <X size={16} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      {members && (
        <form
          className="member-add"
          onSubmit={(e) => {
            e.preventDefault();
            const id = Number(person);
            const who = candidates.find((c) => c.user_id === id);
            if (!who) return;
            void run(() => setMember(projectId, id, role), `${name(who)} was added as ${ROLE_LABELS[role]}`).then(() => setPerson(""));
          }}
        >
          <select aria-label="Person to add" value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">{candidates.length ? "Pick a person…" : "Everyone is a member"}</option>
            {candidates.map((c) => (
              <option key={c.user_id} value={c.user_id}>
                {name(c)}
                {c.email && c.email !== c.name ? ` (${c.email})` : ""}
              </option>
            ))}
          </select>
          <RoleSelect label="Role of the new member" value={role} onChange={setRole} />
          <button type="submit" className="pill small" disabled={!person}>
            <UserPlus size={16} aria-hidden />
            Add
          </button>
        </form>
      )}
    </section>
  );
}
