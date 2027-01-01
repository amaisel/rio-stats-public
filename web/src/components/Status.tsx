import type { ReactNode } from "react";
import { ApiError } from "../api";

export function Loading() {
  return <div className="empty-state" role="status">Loading…</div>;
}

export function ErrorBox({ error }: { error: Error }) {
  const status = error instanceof ApiError ? error.status : null;
  let hint: ReactNode = import.meta.env.MODE === "pages" ? "Try refreshing the demo." : "Check that `uv run rio serve` is running.";
  if (status === 503) hint = "Set RIO_STATS_DIR to your Project Rio StatFiles folder and restart the server.";
  if (status === 404) hint = "That item isn't in your stats yet.";
  return (
    <div className="error-box" role="alert">
      <h2>Couldn't load stats</h2>
      <p className="small">{error.message}</p>
      <p className="small muted">{hint}</p>
    </div>
  );
}

type Loadable = { data: unknown; error: Error | null };

/** True once every request has answered (data or an error). A page that fills several
 *  panels from separate requests waits for all of them, so a panel that answers early
 *  doesn't appear and then get pushed down the page when the one above it arrives. */
export function settled(...states: Loadable[]) {
  return states.every((s) => s.data != null || s.error != null);
}

export function Async<T>({ state, children }: {
  state: { data: T | null; error: Error | null; loading: boolean };
  children: (data: T) => ReactNode;
}) {
  if (state.error && !state.data) return <ErrorBox error={state.error} />;
  if (!state.data) return <Loading />;
  return <>{children(state.data)}</>;
}
