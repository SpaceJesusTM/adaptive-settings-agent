import type { Session } from "../api/types";

/**
 * Participants in a study attempt receive `features` instead of the study condition; developer and free workspaces
 * still receive `condition`. Gate adaptive surfaces on this, never on `condition` directly.
 */
export function sessionAdaptive(session: Pick<Session, "condition" | "features"> | null | undefined): boolean {
  if (!session) return false;
  return session.features ? session.features.adaptive : session.condition === "adaptive";
}

export function sessionHistory(session: Pick<Session, "condition" | "features"> | null | undefined): boolean {
  if (!session) return false;
  return session.features ? session.features.history : session.condition === "adaptive";
}
