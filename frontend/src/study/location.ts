function params() {
  return new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
}

export function workspaceId(): string | null {
  const query = params();
  return query.get("attempt") || query.get("workspace");
}

export function isStudyAttempt() {
  const id = workspaceId();
  return Boolean(id && !id.startsWith("free:"));
}

export function studyLink(studyId?: string, options?: { attempt?: string; free?: boolean }): string {
  const query = new URLSearchParams();
  if (studyId) query.set("study", studyId);
  if (options?.attempt) query.set("attempt", options.attempt);
  if (options?.free) query.set("workspace", `free:${studyId}`);
  return `./${query.size ? "?" + query : ""}`;
}

export function detachedLink(game: string, experimenter: boolean): string {
  const query = new URLSearchParams({ view: "workspace", game, experimenter: experimenter ? "1" : "0" });
  const source = params();
  for (const key of ["study", "attempt", "workspace"]) {
    const value = source.get(key);
    if (value) query.set(key, value);
  }
  return `?${query}`;
}

export function rememberedStudy(participant: string, studyId?: string) {
  const key = `gameplan.participant.${participant.trim().toUpperCase()}`;
  try {
    if (studyId) window.sessionStorage.setItem(key, studyId);
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}
