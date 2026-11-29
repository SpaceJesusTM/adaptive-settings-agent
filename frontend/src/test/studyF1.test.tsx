import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { HistoryDrawer } from "../components/chrome/HistoryDrawer";
import { StudyBar } from "../components/chrome/StudyBar";
import { sessionAdaptive, sessionHistory } from "../store/features";
import { useAppStore } from "../store/useAppStore";
import { StudyLanding } from "../study/StudyFlow";
import { flushStudyEvents, MAX_PENDING_EVENTS, setStudyEventsEnabled, trackStudyEvent } from "../study/events";
import { session } from "./fixtures";

const tasks = [
  { taskId: "A1", order: 1, name: "Personal setup", instruction: "", game: "valorant", capSeconds: 60, kind: "personal" },
  { taskId: "A2", order: 2, name: "Quality goal", instruction: "", game: "valorant", capSeconds: 60, kind: "goal" },
];

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useAppStore.setState({ ready: true, session: session("baseline"), experimenterMode: false, historyOpen: false });
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  window.sessionStorage.clear();
});

it("counts a timed-out task as finished and makes the next task preparable", async () => {
  vi.stubGlobal("fetch", vi.fn(async (path: string) => Response.json(path.endsWith("/protocol") ? { version: "v1", tasks } : {
    studyId: "study-test", participantId: "P01", freeWorkspaceId: "free:study-test",
    tasks: [{ taskId: "A1", status: "timed_out", currentAttemptId: "attempt-a1" }, { taskId: "A2", status: "not_started" }],
  })));
  render(<StudyLanding studyId="study-test" />);
  expect(await screen.findByText(/1 of 2 tasks finished/)).toBeVisible();
  const rows = screen.getAllByRole("listitem");
  expect(within(rows[0]).getByText(/Time is up/)).toBeVisible();
  expect(within(rows[0]).queryByRole("button")).toBeNull();
  expect(within(rows[1]).getByRole("button", { name: "Prepare" })).toBeEnabled();
});

it("gates adaptive surfaces on `features` when present and on `condition` otherwise", () => {
  const participant = { ...session("baseline"), condition: undefined };
  expect(sessionAdaptive({ ...participant, features: { history: true, adaptive: true } })).toBe(true);
  expect(sessionHistory({ ...participant, features: { history: false, adaptive: false } })).toBe(false);
  expect(sessionAdaptive(participant)).toBe(false);
  expect(sessionAdaptive(session("adaptive"))).toBe(true);
  expect(sessionHistory(session("baseline"))).toBe(false);
  expect(sessionAdaptive(null)).toBe(false);
  // `features` wins over a stale or absent condition
  expect(sessionAdaptive({ ...session("adaptive"), features: { history: false, adaptive: false } })).toBe(false);
});

it("keeps History closed for a baseline participant session that carries only `features`", () => {
  const baseline = { ...session("baseline"), condition: undefined, features: { history: false, adaptive: false } };
  useAppStore.setState({ session: baseline, historyOpen: true });
  const views = render(<><StudyBar /><HistoryDrawer /></>);
  expect(screen.queryByRole("button", { name: "History" })).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  views.unmount();
  useAppStore.setState({ historyOpen: false });
  useAppStore.getState().setHistoryOpen(true);
  expect(useAppStore.getState().historyOpen).toBe(false);
  act(() => useAppStore.setState({ session: { ...baseline, features: { history: true, adaptive: true } } }));
  useAppStore.getState().setHistoryOpen(true);
  expect(useAppStore.getState().historyOpen).toBe(true);
});

it("reports failed flushes and dropped events with the next successful batch, once", async () => {
  window.history.replaceState(null, "", "/?workspace=free:gaps");
  setStudyEventsEnabled(true);
  const bodies: Array<Record<string, unknown>> = [];
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (_path: string, options: RequestInit) => {
    bodies.push(JSON.parse(String(options.body)));
    return fail ? Response.json({}, { status: 503 }) : Response.json({ accepted: 1, duplicates: 0 });
  }));
  trackStudyEvent("menu_navigated", { n: 0 });
  await flushStudyEvents();
  await flushStudyEvents();
  expect(bodies[0].meta).toBeUndefined();
  fail = false;
  await flushStudyEvents();
  const gap = bodies[2].meta as { reportId: string; failedFlushes: number; droppedEvents: number };
  expect(gap).toMatchObject({ failedFlushes: 2, droppedEvents: 0 });
  expect(gap.reportId).toMatch(/^[a-f0-9-]{36}$/);
  trackStudyEvent("menu_navigated", { n: 1 });
  await flushStudyEvents();
  expect(bodies[3].meta).toBeUndefined();

  fail = true;
  for (let i = 0; i < MAX_PENDING_EVENTS + 5; i += 1) trackStudyEvent("menu_navigated", { n: i });
  fail = false;
  bodies.length = 0;
  await flushStudyEvents();
  expect(bodies[0].meta).toMatchObject({ droppedEvents: 5 });
});
