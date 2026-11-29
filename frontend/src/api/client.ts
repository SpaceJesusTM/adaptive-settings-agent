import { TAB_SENDER_ID } from "../lib/sync";
import { workspaceId } from "../study/location";
// Thin fetch wrapper. The browser only talks to the local backend (/api); Ollama is never called from here.
import type {
  Catalog,
  ChatMessage,
  ContextEventType,
  CrosshairProfile,
  GameId,
  GameState,
  HistoryBatch,
  ModelStatus,
  PlanMetadata,
  Profile,
  Proposal,
  RelevantNowSet,
  RestageResult,
  RunStatus,
  ScenarioInfo,
  ScopeOverride,
  SearchHit,
  Session,
  Value,
} from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(status: number, code: string, message: string, details: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const INITIATOR_HEADER = "X-GamePlan-Initiator";
export const AUTO = { initiator: "auto" } as const;

let experimenter = () => false;
export function setExperimenterHeader(getMode: () => boolean) {
  experimenter = getMode;
}

export async function request<T>(
  method: string, path: string, body?: unknown,
  options?: { actor?: "participant" | "experimenter"; keepalive?: boolean; initiator?: "auto" },
): Promise<T> {
  const headers: Record<string, string> = {};
  const workspace = workspaceId();
  if (workspace) {
    headers["X-GamePlan-Workspace"] = workspace;
    headers["X-GamePlan-Client-Window"] = TAB_SENDER_ID;
  }
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const actor = options?.actor ?? (experimenter() ? "experimenter" : undefined);
  if (actor) headers["X-GamePlan-Actor"] = actor;
  // Requests the client makes without a participant gesture (polling, follow-up refreshes) are logged as system activity.
  if (options?.initiator) headers[INITIATOR_HEADER] = options.initiator;
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      keepalive: options?.keepalive,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(0, "network", "Cannot reach the local backend. Is it running?", err);
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const d = (data && typeof data === "object" ? data : {}) as { error?: string; message?: string; details?: unknown; detail?: unknown };
    const detail = d.detail && typeof d.detail === "object" && !Array.isArray(d.detail)
      ? d.detail as { error?: string; code?: string; message?: string }
      : undefined;
    const code = d.error ?? detail?.error ?? detail?.code ?? (typeof d.detail === "string" ? d.detail : "http_error");
    const ended = res.status === 409 && code === "attempt_not_active";
    if (ended && workspace) window.dispatchEvent(new Event("study-attempt-ended"));
    const message = ended ? "This task has finished. Your settings are locked."
      : d.message ?? detail?.message ?? (Array.isArray(d.detail) ? "The request was not valid." : String(d.detail ?? res.statusText));
    throw new ApiError(res.status, code, message, d.details ?? d.detail);
  }
  return data as T;
}

export function newRequestId(prefix = "req"): string {
  const rand = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
  return `${prefix}-${rand}`;
}

export const api = {
  health: () => request<{ ok: boolean; version: string }>("GET", "/api/health"),
  modelStatus: (force = false) => request<ModelStatus>("GET", `/api/model/status${force ? "?force=true" : ""}`),
  session: () => request<Session>("GET", "/api/session"),
  updateSession: (patch: Partial<Pick<Session, "condition" | "selectedGame" | "adaptationEnabled" | "aiMode">>) =>
    request<Session>("PUT", "/api/session", patch),
  catalog: (game: GameId) => request<Catalog>("GET", `/api/games/${game}/catalog`),
  state: (game: GameId, auto = false) => request<GameState>("GET", `/api/games/${game}/state`, undefined, auto ? AUTO : undefined),
  search: (game: GameId, q: string) => request<SearchHit[]>("GET", `/api/games/${game}/search?q=${encodeURIComponent(q)}`),
  changeSetting: (game: GameId, settingId: string, value: Value, expectedRevision?: number) =>
    request<HistoryBatch>("PUT", `/api/games/${game}/settings/${encodeURIComponent(settingId)}`, {
      value,
      expectedRevision,
      clientRequestId: newRequestId("chg"),
    }),
  changeBatch: (game: GameId, changes: { settingId: string; value: Value; expectedRevision?: number }[], label?: string) =>
    request<HistoryBatch>("POST", `/api/games/${game}/batch`, { changes, label, clientRequestId: newRequestId("bat") }),
  history: (game: GameId) => request<HistoryBatch[]>("GET", `/api/games/${game}/history`),
  undo: (batchId: string) => request<HistoryBatch>("POST", `/api/history/${batchId}/undo`, { clientRequestId: newRequestId("undo") }),
  restageHistory: (batchId: string) => request<RestageResult>("POST", `/api/history/${batchId}/restage`),
  setPin: (game: GameId, settingId: string, on: boolean) =>
    request<{ pins: string[] }>("PUT", `/api/games/${game}/pins/${encodeURIComponent(settingId)}`, { on }),
  setLock: (game: GameId, settingId: string, on: boolean) =>
    request<{ locks: string[] }>("PUT", `/api/games/${game}/locks/${encodeURIComponent(settingId)}`, { on }),
  proposals: (game: GameId, status?: string, auto = false) =>
    request<Proposal[]>("GET", `/api/games/${game}/proposals${status ? `?status=${status}` : ""}`, undefined, auto ? AUTO : undefined),
  createProposal: (body: {
    game: GameId;
    source: "ai" | "fallback" | "rules";
    runId?: string | null;
    title?: string;
    plan?: PlanMetadata | null;
    items: { settingId: string; proposedValue: Value; why?: string; tradeoff?: string | null; confidence?: string; dimensions?: string[]; basedOn?: string | null }[];
  }) => request<Proposal>("POST", "/api/proposals", body),
  editItem: (proposalId: string, itemId: string, value: Value) =>
    request<Proposal>("PATCH", `/api/proposals/${proposalId}/items/${itemId}`, { value }),
  rebaseItem: (proposalId: string, itemId: string) => request<Proposal>("POST", `/api/proposals/${proposalId}/items/${itemId}/rebase`),
  applyProposal: (proposalId: string, itemIds: string[]) =>
    request<{ proposal: Proposal; batch: HistoryBatch }>("POST", `/api/proposals/${proposalId}/apply`, {
      itemIds,
      idempotencyKey: newRequestId("apply"),
    }),
  rejectProposal: (proposalId: string, itemIds?: string[], reason?: string) =>
    request<Proposal>("POST", `/api/proposals/${proposalId}/reject`, { itemIds, reason }),
  chat: (game: GameId, message: string, uiState: Record<string, unknown>, scopeOverride?: ScopeOverride) =>
    request<RunStatus>("POST", "/api/chat", { game, message, uiState, ...(scopeOverride ? { scopeOverride } : {}) }),
  crosshairProfiles: () => request<CrosshairProfile[]>("GET", "/api/valorant/crosshair/profiles"),
  createCrosshairProfile: (name: string, copyFromCurrent = true) =>
    request<{ profiles: CrosshairProfile[]; activeProfileId: string; batch: HistoryBatch | null }>("POST", "/api/valorant/crosshair/profiles", {
      name,
      copyFromCurrent,
    }),
  selectCrosshairProfile: (profileId: string) =>
    request<{ profiles: CrosshairProfile[]; activeProfileId: string; batch: HistoryBatch | null }>(
      "POST",
      `/api/valorant/crosshair/profiles/${encodeURIComponent(profileId)}/select`,
    ),
  renameCrosshairProfile: (profileId: string, name: string) =>
    request<{ profiles: CrosshairProfile[] }>("PATCH", `/api/valorant/crosshair/profiles/${encodeURIComponent(profileId)}`, { name }),
  deleteCrosshairProfile: (profileId: string) =>
    request<{ profiles: CrosshairProfile[] }>("DELETE", `/api/valorant/crosshair/profiles/${encodeURIComponent(profileId)}`),
  importCrosshairCode: (code: string, name?: string) =>
    request<{ profiles: CrosshairProfile[]; activeProfileId: string; batch: HistoryBatch | null }>(
      "POST",
      "/api/valorant/crosshair/profiles/import",
      { code, name },
    ),
  exportCrosshairCode: (profileId: string) =>
    request<{ profileId: string; name: string; code: string; simulatedNote: string }>(
      "GET",
      `/api/valorant/crosshair/profiles/${encodeURIComponent(profileId)}/export`,
    ),
  run: (runId: string) => request<RunStatus>("GET", `/api/chat/runs/${runId}`, undefined, AUTO),
  cancelRun: (runId: string) => request<RunStatus>("POST", `/api/chat/runs/${runId}/cancel`),
  thread: (game: GameId, auto = false) => request<ChatMessage[]>("GET", `/api/games/${game}/chat`, undefined, auto ? AUTO : undefined),
  clearThread: (game: GameId) => request<{ ok: boolean }>("DELETE", `/api/games/${game}/chat`),
  traces: (game?: GameId) => request<RunStatus[]>("GET", `/api/traces${game ? `?game=${game}` : ""}`),
  relevantNow: (game: GameId, auto = false) =>
    request<RelevantNowSet>("GET", `/api/games/${game}/relevant-now`, undefined, auto ? AUTO : undefined),
  refreshRelevantNow: (game: GameId, auto = false) =>
    request<RelevantNowSet>("POST", `/api/games/${game}/relevant-now/refresh`, undefined, auto ? AUTO : undefined),
  dismissCard: (game: GameId, settingId: string, reason?: string) =>
    request<RelevantNowSet>("POST", `/api/games/${game}/relevant-now/dismiss`, { settingId, reason }),
  markDiscoverChecked: (game: GameId, checkId: string) =>
    request<RelevantNowSet>("POST", `/api/games/${game}/relevant-now/check`, { checkId }),
  revisitOnboarding: (game: GameId) =>
    request<RelevantNowSet>("POST", `/api/games/${game}/relevant-now/onboarding/revisit`),
  contextEventTypes: () => request<ContextEventType[]>("GET", "/api/context-events"),
  setContextEvent: (game: GameId, eventType: string | null) =>
    request<RelevantNowSet>("POST", "/api/context-events", { game, eventType }),
  profile: (game?: GameId, auto = false) =>
    request<Profile>("GET", `/api/profile${game ? `?game=${game}` : ""}`, undefined, auto ? AUTO : undefined),
  addPreference: (body: {
    dimension: string;
    direction: "prioritize" | "deprioritize";
    scope: "durable" | "session";
    source: "user_explicit" | "chat_confirmed";
    game?: GameId;
    note?: string;
  }) => request<{ id: string }>("POST", "/api/profile/preferences", body),
  removePreference: (id: string) => request<{ ok: boolean }>("DELETE", `/api/profile/preferences/${id}`),
  addPersonalFact: (body: {
    factKey: string;
    valueText: string;
    originGame?: GameId | null;
    sourceSettingId?: string | null;
    source: "user_explicit" | "chat_confirmed";
    note?: string;
  }) => request<{ id: string }>("POST", "/api/profile/personal-facts", body),
  removePersonalFact: (id: string) => request<{ ok: boolean }>("DELETE", `/api/profile/personal-facts/${id}`),
  clearSessionGoals: (game: GameId) => request<{ ok: boolean }>("DELETE", `/api/games/${game}/session-goals`),
  stageDiscover: (game: GameId, cardId: string) =>
    request<Proposal>("POST", `/api/games/${game}/relevant-now/stage`, { cardId }),
  scenarios: () => request<ScenarioInfo[]>("GET", "/api/admin/scenarios"),
  reset: (scenario: string, mode: "full" | "ai_only") =>
    request<{ scenario: string; mode: string; backup: string | null; session: Session }>("POST", "/api/admin/reset", { scenario, mode }),
  exportState: () => request<unknown>("GET", "/api/admin/export"),
};
