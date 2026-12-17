import { Link2Off, LogIn } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, closeShared, errorText, openShared, type SharedBundle } from "../api.ts";
import { usePageTitle } from "../components/usePageTitle.ts";
import GrowLoader from "../components/GrowLoader.tsx";
import { VitaWordmark } from "../brand/Logo.tsx";

const DashboardPage = lazy(() => import("./DashboardPage.tsx"));

type State =
  | { status: "loading" }
  | { status: "open"; bundle: SharedBundle }
  | { status: "login" }
  | { status: "error"; message: string };

/** A dashboard opened by a share link (/s/:token, Part 18): read-only, outside the app shell.
 * Members-only links ask for a login (and come back here); public links open for anyone. */
export default function SharedDashboardPage() {
  const token = useParams().token ?? "";
  const [state, setState] = useState<State>({ status: "loading" });
  usePageTitle(state.status === "open" ? state.bundle.dashboard.name : "Shared dashboard");

  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    openShared(token)
      .then((bundle) => !cancelled && setState({ status: "open", bundle }))
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) setState({ status: "login" });
        else setState({ status: "error", message: errorText(err) });
      });
    return () => {
      cancelled = true;
      closeShared(); // the rest of the app talks to the API as usual again
    };
  }, [token]);

  const next = encodeURIComponent(`/s/${token}`);
  return (
    <div className="shared-page">
      <header className="shared-bar">
        <VitaWordmark className="shared-brand" />
        <span className="muted">Shared dashboard · read-only</span>
      </header>
      {state.status === "loading" && <GrowLoader label="Loading the dashboard" className="page-pad max-w-xl" />}
      {state.status === "login" && (
        <div className="shared-message">
          <LogIn size={28} aria-hidden />
          <p>This link is for members of the project. Log in to open it.</p>
          <Link className="button primary" to={`/login?next=${next}`}>
            Log in
          </Link>
        </div>
      )}
      {state.status === "error" && (
        <div className="shared-message">
          <Link2Off size={28} aria-hidden />
          <p>{state.message}</p>
        </div>
      )}
      {state.status === "open" && (
        <Suspense fallback={<GrowLoader label="Loading the dashboard" className="page-pad max-w-xl" />}>
          <DashboardPage sharedId={state.bundle.dashboard.id} />
        </Suspense>
      )}
    </div>
  );
}
