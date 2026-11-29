import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AdaptiveWorkspace } from "../adaptive/AdaptiveWorkspace";
import { api } from "../api/client";
import type { HistoryBatch, RelevantCard } from "../api/types";
import { HistoryDrawer } from "../components/chrome/HistoryDrawer";
import { SliderControl } from "../components/controls/Controls";
import { HudEdgeEditor } from "../games/cs2/HudEdgeEditor";
import { useAppStore } from "../store/useAppStore";
import { StudyControls } from "../study/StudyControls";
import { flushStudyEvents, setStudyEventsEnabled } from "../study/events";
import { CATALOG, SETTINGS, STATE, session } from "./fixtures";

type Sent = { path: string; init: RequestInit; body: Record<string, unknown> | null };

function stubFetch(respond: (path: string, init: RequestInit) => unknown = () => ({ accepted: 1, duplicates: 0 })) {
  const sent: Sent[] = [];
  vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit) => {
    sent.push({ path, init, body: init?.body ? JSON.parse(String(init.body)) : null });
    return Response.json(respond(path, init ?? {}));
  }));
  return sent;
}

const uiEvents = (sent: Sent[]) => sent.filter((s) => s.path === "/api/study/events")
  .flatMap((s) => (s.body?.events as Array<{ type: string; payload: Record<string, unknown>; initiator?: string; correlationId?: string }>));

function card(over: Partial<RelevantCard> = {}): RelevantCard {
  return {
    cardId: "card_a", kind: "change", triggerGroup: "cross_game", settingId: "val.video.bloom", label: "Bloom", path: "Video > Graphics Quality",
    currentValue: "on", currentDisplay: "On", targetValue: "off", targetDisplay: "Off", score: 1, dimension: "performance",
    dimensionLabel: "Performance", whatItDoes: "Glow", whatItDoesSource: "official-doc", why: "w", whyBasis: "official", basedOn: [],
    crossGame: true, tradeoff: null, sourceURL: "https://example.org", verificationStatus: "verified", state: "suggested", ...over,
  };
}

function seed(extra: Record<string, unknown> = {}) {
  useAppStore.setState({
    ready: true, session: session("adaptive"), experimenterMode: false, workspaceOpen: false, workspaceTab: "changes",
    detachedWorkspaceActive: false, catalogs: { valorant: CATALOG }, states: { valorant: STATE },
    byId: { valorant: Object.fromEntries(SETTINGS.map((s) => [s.id, s])) }, byKey: { valorant: Object.fromEntries(SETTINGS.map((s) => [s.key, s])) },
    proposals: { valorant: [] }, pendingVideo: {}, openCards: {}, seenDiscoverIds: { valorant: [], cs2: [] },
    relevantNow: { valorant: { game: "valorant", items: [], trigger: null, createdAt: null, updateAvailable: false } },
    ...extra,
  });
}

beforeEach(() => {
  window.history.replaceState(null, "", "/?attempt=attempt-f3");
  setStudyEventsEnabled(true);
  window.sessionStorage.clear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
  window.sessionStorage.clear();
});

describe("P2 discover badge exposure", () => {
  it("logs discover_badge_visible once per distinct count, even with the workspace collapsed", async () => {
    const sent = stubFetch();
    seed();
    const set = (items: RelevantCard[]) => act(() => useAppStore.setState({
      relevantNow: { valorant: { game: "valorant", items, trigger: null, createdAt: null, updateAvailable: false } },
    }));
    render(<AdaptiveWorkspace game="valorant" mode="docked" />);
    await flushStudyEvents();
    expect(uiEvents(sent).filter((e) => e.type === "discover_badge_visible")).toHaveLength(0);
    set([card(), card({ cardId: "card_b", settingId: "val.video.vsync" })]);
    set([card(), card({ cardId: "card_b", settingId: "val.video.vsync" })]);   // same count again: not a new exposure
    set([card()]);
    set([card(), card({ cardId: "card_b", settingId: "val.video.vsync" })]);   // back to a count already logged
    await flushStudyEvents();
    const badge = uiEvents(sent).filter((e) => e.type === "discover_badge_visible");
    expect(badge.map((e) => e.payload.count)).toEqual([2, 1]);
    expect(badge[0].payload).toMatchObject({ workspace: "collapsed", dotVisible: true, unseenCount: 2, game: "valorant" });
  });

  it("stays silent outside a study workspace", async () => {
    window.history.replaceState(null, "", "/");
    const sent = stubFetch();
    seed({ relevantNow: { valorant: { game: "valorant", items: [card()], trigger: null, createdAt: null, updateAvailable: false } } });
    render(<AdaptiveWorkspace game="valorant" mode="docked" />);
    await flushStudyEvents();
    expect(sent).toHaveLength(0);
  });
});

describe("P2 automatic activity is marked", () => {
  it("sends X-GamePlan-Initiator: auto only for automatic relevant-now, polling and refresh reads", async () => {
    const sent = stubFetch(() => ({ items: [], updateAvailable: false }));
    await api.relevantNow("valorant", true);
    await api.refreshRelevantNow("valorant", true);
    await api.run("run_1");
    await api.relevantNow("valorant");
    await api.refreshRelevantNow("valorant");
    expect(sent.map((s) => (s.init.headers as Record<string, string>)["X-GamePlan-Initiator"])).toEqual(["auto", "auto", "auto", undefined, undefined]);
  });

  it("marks the review-tray visibility an auto event unless the participant opened the tray", async () => {
    const sent = stubFetch();
    seed({ workspaceOpen: true });
    render(<AdaptiveWorkspace game="valorant" mode="docked" />);
    await userEvent.click(screen.getByRole("tab", { name: /Pinned/ }));
    await userEvent.click(screen.getByRole("tab", { name: /Changes/ }));
    await flushStudyEvents();
    const tray = uiEvents(sent).filter((e) => e.type === "review_tray_opened");
    expect(tray.map((e) => [e.payload.trigger, e.initiator])).toEqual([["auto", "auto"], ["user", undefined]]);
  });
});

describe("P2 history interactions", () => {
  const batch = (over: Partial<HistoryBatch>): HistoryBatch => ({
    batchId: "bat_1", game: "valorant", source: "manual", sourceLabel: "Manual", label: "Bloom", proposalId: null, condition: "adaptive",
    createdAt: new Date().toISOString(), undoesBatchId: null, undoneByBatchId: null, undoable: true, events: [], gameRevision: 1, values: {}, ...over,
  });

  it("logs drawer open, entry review/revisit, undo and restage clicks with entry ids", async () => {
    const sent = stubFetch();
    seed({
      historyOpen: false,
      history: { valorant: [
        batch({}),
        batch({ batchId: "bat_2", entryType: "discover_inspection", undoable: false, discoverCard: card({ cardId: "card_i", kind: "inspect", state: "checked" }) }),
      ] },
    });
    vi.spyOn(api, "history").mockResolvedValue(useAppStore.getState().history.valorant ?? []);
    vi.spyOn(useAppStore.getState(), "undo").mockResolvedValue();
    vi.spyOn(useAppStore.getState(), "restageHistoryBatch").mockResolvedValue();
    render(<HistoryDrawer />);
    act(() => useAppStore.getState().setHistoryOpen(true));
    await userEvent.click(await screen.findByText("Review / Revisit"));
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await userEvent.click(screen.getByRole("button", { name: /Review & restage/ }));
    await flushStudyEvents();
    const events = uiEvents(sent).filter((e) => e.type.startsWith("history_"));
    expect(events.map((e) => [e.type, e.correlationId])).toEqual([
      ["history_drawer_opened", undefined],
      ["history_entry_reviewed", "bat_2"],
      ["history_undo_clicked", "bat_1"],
      ["history_restage_clicked", "bat_1"],
    ]);
    expect(events[1].payload).toMatchObject({ action: "revisit", cardId: "card_i" });
  });
});

describe("P2 neutral start surface", () => {
  it("opens a study attempt on the game's first tab and sub-tab, not the inherited Video > Graphics Quality", async () => {
    const sent = stubFetch();
    vi.spyOn(api, "catalog").mockResolvedValue(CATALOG);
    vi.spyOn(api, "state").mockResolvedValue(STATE);
    useAppStore.setState({ catalogs: {}, nav: { valorant: { tabId: "video", subtabId: "graphics_quality" }, cs2: { tabId: "video", subtabId: "advanced" } } });
    await useAppStore.getState().loadGame("valorant");
    expect(useAppStore.getState().nav.valorant).toEqual({ tabId: "general", subtabId: "general" });
    act(() => useAppStore.getState().navigate("valorant", "video", "graphics_quality"));
    useAppStore.getState().resetNavForStudyStart();
    expect(useAppStore.getState().nav.valorant).toEqual({ tabId: "general", subtabId: "general" });
    expect(sent.filter((s) => s.path === "/api/study/events")).toHaveLength(0);
  });

  it("leaves Free Exploration and developer navigation unchanged", async () => {
    window.history.replaceState(null, "", "/?workspace=free:study-1");
    vi.spyOn(api, "catalog").mockResolvedValue(CATALOG);
    vi.spyOn(api, "state").mockResolvedValue(STATE);
    useAppStore.setState({ catalogs: {}, nav: { valorant: { tabId: "video", subtabId: "graphics_quality" }, cs2: { tabId: "video", subtabId: "advanced" } } });
    await useAppStore.getState().loadGame("valorant");
    expect(useAppStore.getState().nav.valorant).toEqual({ tabId: "video", subtabId: "graphics_quality" });
    useAppStore.getState().resetNavForStudyStart();
    expect(useAppStore.getState().nav.valorant).toEqual({ tabId: "video", subtabId: "graphics_quality" });
  });
});

describe("P2 A1 redundant volume submission", () => {
  const volume = { ...SETTINGS[0], id: "val.audio.overall_volume", controlType: "slider" as const, min: 0, max: 100, step: 1, precision: 0, display: null };

  it("submits one write when a typed value is confirmed with Enter and then blurred", async () => {
    const onChange = vi.fn();
    render(<SliderControl game="valorant" setting={volume} value={0} onChange={onChange} labelId="l" />);
    const box = screen.getByRole("textbox");
    await userEvent.clear(box);
    await userEvent.type(box, "70{Enter}");
    fireEvent.blur(box);
    await userEvent.tab();
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith(70);
  });

  it("submits one write for a slider drag, its pointer-up and the key-up or blur that follows", () => {
    const onChange = vi.fn();
    render(<SliderControl game="valorant" setting={volume} value={0} onChange={onChange} labelId="l" />);
    const range = screen.getByRole("slider");
    fireEvent.change(range, { target: { value: "70" } });
    fireEvent.pointerUp(range);
    fireEvent.keyUp(range, { key: "Tab" });
    fireEvent.blur(range);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith(70);
  });

  it("does not send the same value twice while the first write and state refresh are still in flight", async () => {
    window.history.replaceState(null, "", "/");
    seed();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const change = vi.spyOn(api, "changeSetting").mockImplementation(async () => {
      await gate;
      return { events: [], noop: false } as unknown as HistoryBatch;
    });
    vi.spyOn(api, "state").mockResolvedValue(STATE);
    vi.spyOn(api, "proposals").mockResolvedValue([]);
    vi.spyOn(api, "thread").mockResolvedValue([]);
    vi.spyOn(api, "profile").mockResolvedValue({} as never);
    vi.spyOn(api, "relevantNow").mockResolvedValue({ game: "valorant", items: [], trigger: null, createdAt: null, updateAvailable: false });
    const first = useAppStore.getState().changeSetting("valorant", "val.video.anti_aliasing", "none");
    const second = useAppStore.getState().changeSetting("valorant", "val.video.anti_aliasing", "none");
    release();
    await Promise.all([first, second]);
    expect(change).toHaveBeenCalledTimes(1);
    await useAppStore.getState().changeSetting("valorant", "val.video.anti_aliasing", "none");   // a later, separate interaction
    expect(change).toHaveBeenCalledTimes(2);
  });
});

describe("P2 HUD readout", () => {
  it("shows the live numeric value and percent while a slider moves, before Done", () => {
    const view = { game: "cs2", adaptive: false, byId: {}, byKey: {}, values: { "cs2.video.hud_edge_x": 1, "cs2.video.hud_edge_y": 1 }, pending: {}, staged: {} } as never;
    const { container } = render(<HudEdgeEditor view={view} />);
    const horizontal = screen.getByLabelText("Horizontal Adjustment");
    expect(container.querySelectorAll(".ctl-slider-value")[0]).toHaveTextContent("1.00");
    fireEvent.change(horizontal, { target: { value: "0.87" } });
    expect(container.querySelectorAll(".ctl-slider-value")[0]).toHaveTextContent("0.87");
    expect(container.querySelectorAll(".ctl-slider-suffix")[0]).toHaveTextContent("87%");
    expect(screen.getByRole("img")).toHaveAccessibleName(/Horizontal 87%/);
    expect(screen.getByRole("button", { name: "Done" })).toBeEnabled();
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("P1 experimenter data kind", () => {
  it("creates a study with an explicit data kind that defaults to a real participant", async () => {
    window.history.replaceState(null, "", "/");
    const sent = stubFetch((path, init) => {
      if (path.endsWith("/protocol")) return { version: "v1", tasks: [] };
      if (init.method === "POST") return { studyId: "study-f3", participantId: "R9", freeWorkspaceId: "free:study-f3", tasks: [] };
      return [];
    });
    render(<StudyControls />);
    await userEvent.type(await screen.findByLabelText(/Participant ID/), "R9");
    const kind = screen.getByLabelText(/Data kind/) as HTMLSelectElement;
    expect(kind.value).toBe("participant");
    expect(kind).toBeRequired();
    await userEvent.selectOptions(kind, "simulated_rehearsal");
    await userEvent.click(screen.getByRole("button", { name: "Create participant" }));
    const create = sent.find((s) => s.init.method === "POST" && s.path === "/api/study/studies");
    expect(create?.body).toEqual({ participantId: "R9", dataKind: "simulated_rehearsal" });
  });
});
