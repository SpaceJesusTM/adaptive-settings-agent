import { request } from "../api/client";
import type { GameId } from "../api/types";
import { TAB_SENDER_ID } from "../lib/sync";

export type AttemptStatus = "prepared" | "in_progress" | "completed" | "timed_out" | "abandoned";
export type TaskStatus = AttemptStatus | "not_started" | "unavailable";
export type FinishReason = "declared" | "cap" | "abandoned" | "experimenter_stop";
export type NoteKind = "note" | "hint" | "intervention" | "interruption" | "prompted_discovery" | "navigation_probe";

export interface ProtocolTask {
  taskId: string;
  order: number;
  name: string;
  instruction: string;
  game: GameId;
  capSeconds: number;
  kind: string;
}

export interface Attempt {
  attemptId: string;
  studyId: string;
  taskId: string;
  workspaceId: string;
  game: GameId;
  status: AttemptStatus;
  timeCapsEnforced?: boolean;
  startedAt?: string | null;
  deadlineAt?: string | null;
  finishedAt?: string | null;
  serverNow?: string;
  finishReason?: FinishReason | null;
}
export interface StudyTask {
  taskId: string;
  status: TaskStatus;
  attempts?: Pick<Attempt, "attemptId" | "status">[];
  currentAttemptId?: string | null;
}
export type DataKind = "participant" | "simulated_rehearsal" | "developer";
export interface StudySummary {
  studyId: string;
  participantId: string;
  dataKind?: DataKind;
}
export interface Study extends StudySummary {
  freeWorkspaceId: string;
  timeCapsEnforced?: boolean;
  tasks: StudyTask[];
}

const exp = { actor: "experimenter" } as const;
const id = encodeURIComponent;
const base = "/api/study";
const studyPath = (study: string) => `${base}/studies/${id(study)}`;
const attemptPath = (attempt: string) => `${base}/attempts/${id(attempt)}`;

export const studyApi = {
  protocol: () => request<{ version: string; tasks: ProtocolTask[] }>("GET", `${base}/protocol`),
  list: () => request<StudySummary[]>("GET", `${base}/studies`, undefined, exp),
  create: (participantId: string, dataKind: DataKind = "participant") =>
    request<Study>("POST", `${base}/studies`, { participantId, dataKind }, exp),
  get: (study: string, experimenter = false) => request<Study>("GET", studyPath(study), undefined, experimenter ? exp : { actor: "participant" }),
  prepare: (study: string, task: string, options: { reason?: string; sourceAttemptOverride?: string | boolean } = {}, experimenter = false) =>
    request<Attempt>("POST", `${studyPath(study)}/tasks/${id(task)}/attempts`, options, experimenter ? exp : { actor: "participant" }),
  unavailable: (study: string, task: string, reason: string) => request<{
    studyId: string;
    taskId: string;
    status: "unavailable";
    unavailabilityId: string;
    recordedAt: string;
    reason: string;
    priorAttemptId: string | null;
  }>("POST", `${studyPath(study)}/tasks/${id(task)}/unavailable`, { reason }, exp),
  attempt: (attempt: string) => request<Attempt>("GET", attemptPath(attempt), undefined, { actor: "participant" }),
  start: (attempt: string) => request<Attempt>("POST", `${attemptPath(attempt)}/start`, { clientWindowId: TAB_SENDER_ID }, { actor: "participant" }),
  finish: (attempt: string, reason: FinishReason, experimenter = false) => request<Attempt>(
    "POST", `${attemptPath(attempt)}/finish`, { reason, clientWindowId: TAB_SENDER_ID }, experimenter ? exp : { actor: "participant" },
  ),
  detail: (attempt: string) => request<unknown>("GET", `${attemptPath(attempt)}/detail`, undefined, exp),
  note: (study: string, body: { taskId?: string; attemptId?: string; kind: NoteKind; text: string; target?: string; startTs?: string; endTs?: string; outcome?: string }) =>
    request<unknown>("POST", `${studyPath(study)}/notes`, body, exp),
  assessment: (study: string, body: { taskId?: string; attemptId?: string; instrument: string; responses: Record<string, unknown> }) =>
    request<unknown>("POST", `${studyPath(study)}/assessments`, body, exp),
  export: (study: string, table?: string) => request<unknown>("GET",
    `${studyPath(study)}/export${table ? `.csv?table=${id(table)}` : ""}`, undefined, exp),
};
