import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AdaptiveWorkspace } from "../adaptive/AdaptiveWorkspace";
import { StandaloneWorkspace } from "../adaptive/StandaloneWorkspace";
import { api } from "../api/client";
import { HistoryDrawer } from "../components/chrome/HistoryDrawer";
import { StudyBar } from "../components/chrome/StudyBar";
import { useAppStore } from "../store/useAppStore";
import { AttemptFlow, StudyLanding } from "../study/StudyFlow";
import { flushStudyEvents, setStudyEventsEnabled, trackStudyEvent } from "../study/events";
import type { Attempt, ProtocolTask } from "../study/api";
import { session } from "./fixtures";

const task: ProtocolTask = {
  taskId: "A1", order: 1, name: "Personal setup", instruction: "Configure the menu as you usually would.",
  game: "valorant", capSeconds: 60, kind: "personal",
};
const base = {
  attemptId: "attempt-test", workspaceId: "attempt-test", studyId: "study-test", taskId: "A1", game: "valorant",
} as const;

function mockFlow(initial: Attempt["status"], capMs: number | null = 60_000) {
  let status = initial;
  const serverTime = Date.now();
  const state = () => ({
    ...base, status, serverNow: new Date(serverTime).toISOString(),
    startedAt: status === "prepared" ? null : new Date(serverTime).toISOString(),
    timeCapsEnforced: capMs === null ? false : undefined,
    deadlineAt: status === "in_progress" && capMs !== null ? new Date(serverTime + capMs).toISOString() : null,
  });
  const fetchMock = vi.fn(async (path: string, options: RequestInit) => {
    if (path.endsWith("/protocol")) return Response.json({ version: "v1", tasks: [task] });
    if (path === "/api/study/studies") return Response.json([]);
    if (path === "/api/study/studies/study-test") {
      return Response.json({ studyId: base.studyId, participantId: "TEST", tasks: [{ ...task, attempts: [state()] }] });
    }
    if (path.endsWith("/start")) {
      status = "in_progress";
      return Response.json(state());
    }
    if (path.endsWith("/finish")) {
      status = JSON.parse(String(options.body)).reason === "cap" ? "timed_out" : "completed";
      return Response.json(state());
    }
    if (path === "/api/session") return Response.json({ error: "attempt_not_active" }, { status: 409 });
    return Response.json(state());
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const flow = () => <AttemptFlow attemptId={base.attemptId} renderPlatform={(card) => <div>{card}<button>Simulator control</button></div>} />;

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useAppStore.setState({ ready: true, session: session("baseline"), experimenterMode: false, historyOpen: false, workspaceOpen: false, fatal: null });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("study orchestration", () => {
  it("preloads prepared instructions, starts only on click, and confirms declared finish", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test");
    const fetch = mockFlow("prepared");
    render(flow());
    const start = await screen.findByRole("button", { name: "Start task" });
    expect(screen.getByText(task.instruction)).toBeVisible();
    expect(screen.getByText("Time limit 1 min")).toBeVisible();
    expect(fetch.mock.calls.some(([path]) => path.endsWith("/start"))).toBe(false);
    fireEvent.click(start);
    expect(await screen.findByRole("button", { name: "Simulator control" })).toBeVisible();
    expect(screen.getByLabelText("Time remaining")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Current task" })).getByText(task.instruction)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "I'm done" }));
    expect(fetch.mock.calls.some(([path]) => path.endsWith("/finish"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Confirm finish" }));
    expect(await screen.findByRole("heading", { name: "Task finished" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Simulator control" })).toBeNull();
    const request = fetch.mock.calls.find(([path]) => path.endsWith("/start"))?.[1];
    expect(new Headers(request?.headers).get("X-GamePlan-Workspace")).toBe(base.attemptId);
    expect(JSON.parse(String(request?.body))).toHaveProperty("clientWindowId");
  });

  it("hides the cap on uncapped instructions and resumed tasks while allowing confirmed Finish", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test");
    const fetch = mockFlow("prepared", null);
    const view = render(flow());
    const start = await screen.findByRole("button", { name: "Start task" });
    expect(screen.queryByText(/time limit|1 min/i)).toBeNull();
    fireEvent.click(start);
    expect(await screen.findByRole("button", { name: "Simulator control" })).toBeVisible();
    view.unmount();
    render(flow());
    expect(await screen.findByRole("button", { name: "Simulator control" })).toBeVisible();
    expect(screen.queryByLabelText("Time remaining")).toBeNull();
    expect(screen.queryByText(/time limit|1 min|time is up|time caps/i)).toBeNull();
    act(() => useAppStore.setState({ experimenterMode: true }));
    expect(screen.getByText("Time caps: disabled")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "I'm done" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm finish" }));
    expect(await screen.findByRole("heading", { name: "Task finished" })).toBeVisible();
    const finishes = fetch.mock.calls.filter(([path]) => path.endsWith("/finish"));
    expect(finishes.map(([, request]) => JSON.parse(String(request.body)).reason)).toEqual(["declared"]);
  });

  it("resumes from the server without starting twice and submits the cap once", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test&view=workspace");
    const fetch = mockFlow("in_progress", 450);
    render(flow());
    expect(await screen.findByRole("button", { name: "Simulator control" })).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Time is up" }, { timeout: 1800 })).toBeVisible();
    await waitFor(() => expect(fetch.mock.calls.filter(([path]) => path.endsWith("/finish"))).toHaveLength(1));
    expect(fetch.mock.calls.some(([path]) => path.endsWith("/start"))).toBe(false);
    const finish = fetch.mock.calls.find(([path]) => path.endsWith("/finish"))?.[1];
    expect(JSON.parse(String(finish?.body)).reason).toBe("cap");
  });

  it("flushes queued UI events before the finish request, and a failed or hung flush never blocks Finish", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test");
    for (const events of ["ok", "fail", "hang"] as const) {
      const fetch = mockFlow("in_progress");
      const flow_ = fetch.getMockImplementation()!;
      const order: string[] = [];
      let release: () => void = () => undefined;
      fetch.mockImplementation(async (path: string, options: RequestInit) => {
        if (path.endsWith("/events")) {
          order.push("events");
          if (events === "hang") return new Promise<Response>((resolve) => { release = () => resolve(Response.json({}, { status: 503 })); });
          if (events === "fail") return Response.json({}, { status: 503 });
          await new Promise((resolve) => setTimeout(resolve, 40));
          order.push("events-done");
          return Response.json({ accepted: 1, duplicates: 0 });
        }
        if (path.endsWith("/finish")) order.push("finish");
        return flow_(path, options);
      });
      const view = render(flow());
      await screen.findByRole("button", { name: "Simulator control" });
      trackStudyEvent("setting_inspected", {}, { settingId: "val.video.bloom" });
      fireEvent.click(screen.getByRole("button", { name: "I'm done" }));
      fireEvent.click(screen.getByRole("button", { name: "Confirm finish" }));
      expect(await screen.findByRole("heading", { name: "Task finished" }, { timeout: 3000 })).toBeVisible();
      expect(order).toEqual(events === "ok" ? ["events", "events-done", "finish"] : ["events", "finish"]);
      release(); // let the module-level in-flight batch settle so it cannot leak into later tests
      await flushStudyEvents();
      view.unmount();
      window.sessionStorage.clear();
      vi.unstubAllGlobals();
    }
  });

  it("flushes events still queued when leaving through Back to study tasks", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test");
    const fetch = mockFlow("in_progress");
    const flow_ = fetch.getMockImplementation()!;
    let eventsOk = false;
    const posted: string[] = [];
    fetch.mockImplementation(async (path: string, options: RequestInit) => {
      if (path.endsWith("/events")) {
        if (!eventsOk) return Response.json({}, { status: 503 });
        posted.push("events");
        return Response.json({ accepted: 1, duplicates: 0 });
      }
      return flow_(path, options);
    });
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    render(flow());
    await screen.findByRole("button", { name: "Simulator control" });
    trackStudyEvent("setting_inspected", {}, { settingId: "val.video.bloom" });
    fireEvent.click(screen.getByRole("button", { name: "I'm done" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm finish" }));
    const back = await screen.findByRole("link", { name: "Back to study tasks" });
    eventsOk = true;
    expect(fireEvent.click(back)).toBe(false); // navigation is held until the queue has been flushed
    await waitFor(() => expect(assign).toHaveBeenCalled());
    expect(posted).toEqual(["events"]);
    window.sessionStorage.clear();
  });

  it("freezes controls on an attempt_not_active conflict even while the status reload is stale", async () => {
    window.history.replaceState(null, "", "/?study=study-test&attempt=attempt-test");
    mockFlow("in_progress");
    render(flow());
    await screen.findByRole("button", { name: "Simulator control" });
    await act(async () => {
      await expect(api.session()).rejects.toMatchObject({ code: "attempt_not_active" });
    });
    expect(screen.getByText("Your settings for this task are locked.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Simulator control" })).toBeNull();
  });

  it("shows ordered friendly names and isolated Free and resume links", async () => {
    const other = { ...task, taskId: "B4", order: 8, name: "Volume recovery" };
    vi.stubGlobal("fetch", vi.fn(async (path: string) => Response.json(path.endsWith("/protocol") ? {
      version: "v1", tasks: [other, task],
    } : {
      studyId: base.studyId, participantId: "P01", freeWorkspaceId: `free:${base.studyId}`,
      tasks: [{ taskId: "A1", status: "in_progress", currentAttemptId: base.attemptId }],
    })));
    render(<StudyLanding studyId={base.studyId} />);
    expect(await screen.findByRole("link", { name: "Resume" })).toHaveAttribute("href", "./?study=study-test&attempt=attempt-test");
    expect(screen.getByRole("link", { name: "Open Free Exploration" })).toHaveAttribute("href", "./?study=study-test&workspace=free%3Astudy-test");
    expect(screen.getAllByRole("listitem").map((row) => within(row).getByRole("heading").textContent)).toEqual(["Personal setup", "Volume recovery"]);
    expect(screen.queryByText(/baseline|adaptive|rubric/i)).toBeNull();
  });
  it("records unavailable recovery as an experimenter action and opens the next task", async () => {
    useAppStore.setState({ experimenterMode: true });
    const recovery = { ...task, taskId: "A4", order: 4, name: "Volume recovery", kind: "recovery" };
    const next = { ...task, taskId: "B1", order: 5, name: "CS2 setup", game: "cs2" };
    let unavailable = false;
    const fetch = vi.fn(async (path: string, options: RequestInit) => {
      if (path.endsWith("/unavailable")) {
        expect(new Headers(options.headers).get("X-GamePlan-Actor")).toBe("experimenter");
        expect(JSON.parse(String(options.body))).toEqual({ reason: "No volume change" });
        unavailable = true;
        return Response.json({ studyId: base.studyId, taskId: recovery.taskId, status: "unavailable" });
      }
      if (path.endsWith("/protocol")) return Response.json({ version: "v1", tasks: [recovery, next] });
      if (path.endsWith("/studies")) return Response.json([{ studyId: base.studyId, participantId: "P01" }]);
      return Response.json({
        studyId: base.studyId, participantId: "P01", freeWorkspaceId: `free:${base.studyId}`,
        tasks: [
          { taskId: recovery.taskId, status: unavailable ? "unavailable" : "not_started", attempts: [] },
          { taskId: next.taskId, status: "not_started", attempts: [] },
        ],
      });
    });
    vi.stubGlobal("fetch", fetch);
    render(<StudyLanding studyId={base.studyId} />);
    const admin = within(await screen.findByRole("region", { name: "Participant study" }));
    const mark = await admin.findByRole("button", { name: "Mark task unavailable" });
    expect(mark).toBeDisabled();
    fireEvent.change(admin.getByLabelText("Setup or retry reason"), { target: { value: "No volume change" } });
    fireEvent.click(mark);
    expect(await admin.findByText("Task marked unavailable.")).toBeVisible();
    const nextRow = screen.getAllByRole("listitem").find((row) => row.textContent?.includes("CS2 setup"));
    expect(nextRow).toBeDefined();
    expect(within(nextRow!).getByRole("button", { name: "Prepare" })).toBeVisible();
    expect(screen.queryByText("No volume change")).toBeNull();
  });

});

it("keeps baseline History inaccessible in both layouts and reveals it for experimenters only", () => {
  useAppStore.setState({ historyOpen: true });
  const views = render(<><StudyBar /><StandaloneWorkspace /><HistoryDrawer /></>);
  expect(screen.queryByRole("button", { name: "History" })).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("tab", { name: "Chat" })).toBeNull();
  act(() => useAppStore.setState({ experimenterMode: true }));
  expect(screen.getAllByRole("button", { name: "History" })).toHaveLength(2);
  expect(screen.getByRole("dialog", { name: /change history/ })).toBeVisible();
  act(() => useAppStore.setState({ experimenterMode: false }));
  expect(screen.queryByRole("dialog")).toBeNull();
  views.unmount();
});

it("resizes with the keyboard, clamps height and remembers it when the dock is reopened", () => {
  useAppStore.setState({ session: session("adaptive"), workspaceOpen: true });
  const first = render(<AdaptiveWorkspace game="valorant" />);
  const separator = screen.getByRole("separator", { name: "Resize workspace" });
  const before = Number(separator.getAttribute("aria-valuenow"));
  fireEvent.keyDown(separator, { key: "ArrowUp" });
  expect(separator).toHaveAttribute("aria-valuenow", String(before + 24));
  fireEvent.keyDown(separator, { key: "End" });
  const max = separator.getAttribute("aria-valuemax");
  expect(separator).toHaveAttribute("aria-valuenow", max);
  fireEvent.click(screen.getByRole("button", { name: "Collapse Workspace" }));
  expect(screen.queryByRole("separator")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: /^Pinned/ }));
  expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", max);
  first.unmount();
  render(<AdaptiveWorkspace game="valorant" />);
  expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", max);
});

it("batches workspace events and retries with the same dedupe UUIDs and client-window ID", async () => {
  window.history.replaceState(null, "", "/?workspace=free:events");
  setStudyEventsEnabled(true);
  const attempted: RequestInit[] = [];
  const fetch = vi.fn(async (_path: string, options: RequestInit) => {
    attempted.push(options);
    return attempted.length === 1 ? Response.json({}, { status: 503 }) : Response.json({ accepted: 2, duplicates: 0 });
  });
  vi.stubGlobal("fetch", fetch);
  trackStudyEvent("menu_navigated", { game: "valorant" });
  trackStudyEvent("setting_inspected", {}, { settingId: "val.video.bloom" });
  await flushStudyEvents();
  await flushStudyEvents();
  expect(fetch).toHaveBeenCalledTimes(2);
  const [first, retry] = attempted.map((request) => JSON.parse(String(request.body)).events);
  expect(first).toEqual(retry);
  expect(first).toHaveLength(2);
  expect(first[0].clientEventId).toMatch(/^[a-f0-9-]{36}$/);
  expect(first[0].clientEventId).not.toBe(first[1].clientEventId);
  expect(first[0].clientWindowId).toBe(first[1].clientWindowId);
  expect(new Headers(attempted[0].headers).get("X-GamePlan-Workspace")).toBe("free:events");
  window.history.replaceState(null, "", "/?mode=developer");
  trackStudyEvent("menu_navigated");
  await flushStudyEvents();
  expect(fetch).toHaveBeenCalledTimes(2);
});
