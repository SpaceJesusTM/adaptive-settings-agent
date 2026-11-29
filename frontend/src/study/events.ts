import { request } from "../api/client";
import { TAB_SENDER_ID } from "../lib/sync";
import { isStudyAttempt, workspaceId } from "./location";

interface StudyEvent {
  clientEventId: string;
  clientWindowId: string;
  workspaceId: string;
  clientTs: string;
  type: string;
  payload: Record<string, unknown>;
  settingId?: string;
  correlationId?: string;
}

type Actor = "participant" | "experimenter";
type Queued = { actor: Actor; event: StudyEvent };
let actorMode = () => false;
let loadedWorkspace: string | null = null;
let pending: Queued[] = [];
let timer: ReturnType<typeof setTimeout> | undefined;
let inFlight: Promise<void> | undefined;
let enabled = !isStudyAttempt();

export function configureStudyEvents(getActor: () => boolean) {
  actorMode = getActor;
}

export function studyWorkspaceActive() {
  return !isStudyAttempt() || enabled;
}

export function setStudyEventsEnabled(on: boolean) {
  enabled = on;
}

function load() {
  const workspace = workspaceId();
  if (workspace === loadedWorkspace) return workspace;
  loadedWorkspace = workspace;
  pending = [];
  if (workspace) {
    try {
      pending = JSON.parse(sessionStorage.getItem(`gameplan.events.${workspace}`) ?? "[]") as Queued[];
    } catch {
      pending = [];
    }
  }
  return workspace;
}

function persist() {
  try {
    if (loadedWorkspace) sessionStorage.setItem(`gameplan.events.${loadedWorkspace}`, JSON.stringify(pending));
  } catch {
    // The in-memory queue remains available if storage is full or blocked.
  }
}

function schedule(delay = 350) {
  timer ??= setTimeout(() => {
    timer = undefined;
    void flushStudyEvents();
  }, delay);
}

export function trackStudyEvent(
  type: string,
  payload: Record<string, unknown> = {},
  ids: { settingId?: string; correlationId?: string } = {},
) {
  const workspace = load();
  if (!workspace || !enabled) return;
  pending.push({
    actor: actorMode() ? "experimenter" : "participant",
    event: {
      clientEventId: crypto.randomUUID(),
      clientWindowId: TAB_SENDER_ID,
      workspaceId: workspace,
      clientTs: new Date().toISOString(),
      type,
      payload,
      ...ids,
    },
  });
  persist();
  schedule();
}

export function flushStudyEvents(): Promise<void> {
  if (inFlight) return inFlight;
  if (!load() || !pending.length) return Promise.resolve();
  const actor = pending[0].actor;
  const nextActor = pending.findIndex((item) => item.actor !== actor);
  const batch = pending.slice(0, nextActor < 0 ? 20 : Math.min(nextActor, 20));
  const workspace = loadedWorkspace;
  let delay = 0;
  inFlight = request("POST", "/api/study/events", { events: batch.map((item) => item.event) }, { actor, keepalive: true })
    .then(() => {
      if (loadedWorkspace !== workspace) return;
      pending.splice(0, batch.length);
      persist();
    })
    .catch(() => { delay = 1500; })
    .finally(() => {
      inFlight = undefined;
      if (pending.length) schedule(delay);
    });
  return inFlight;
}

export function hasPendingStudyEvents() {
  load();
  return pending.length > 0;
}

/**
 * Flush every queued event (not just one batch of 20) before a lifecycle request such as Finish, so an inspection made
 * just before it is not left behind. Bounded: a failed or slow flush gives up after `timeoutMs` and never blocks Finish.
 */
export async function drainStudyEvents(timeoutMs = 1500): Promise<void> {
  if (timer) {
    clearTimeout(timer);
    timer = undefined;
  }
  let giveUp: ReturnType<typeof setTimeout> | undefined;
  const work = (async () => {
    while (load() && pending.length) {
      const before = pending.length;
      await flushStudyEvents();
      if (pending.length >= before) break; // a failed flush retries later through the normal schedule
    }
  })().catch(() => undefined);
  try {
    await Promise.race([work, new Promise<void>((resolve) => { giveUp = setTimeout(resolve, timeoutMs); })]);
  } finally {
    clearTimeout(giveUp);
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => void flushStudyEvents());
  if (load() && pending.length) schedule();
}
