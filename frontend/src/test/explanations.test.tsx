import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { PreferencesPanel } from "../adaptive/AssistantPanel";
import { Chat } from "../adaptive/Chat";
import { RecommendationCard, type CardModel } from "../adaptive/RecommendationCard";
import type { AssistantResponse, CrossGameComparison, Explanation, Profile } from "../api/types";
import { useAppStore } from "../store/useAppStore";
import { CATALOG, SETTINGS, STATE, session } from "./fixtures";

const NOW = new Date().toISOString();

function seed(extra: Record<string, unknown> = {}) {
  useAppStore.setState({
    ready: true,
    session: { ...session("adaptive"), selectedGame: "cs2" },
    experimenterMode: false,
    catalogs: { valorant: CATALOG },
    byId: { valorant: Object.fromEntries(SETTINGS.map((s) => [s.id, s])) },
    states: { valorant: STATE },
    proposals: { cs2: [], valorant: [] },
    chat: {},
    ...extra,
  });
}

function response(partial: Partial<AssistantResponse>): AssistantResponse {
  return {
    intent: "explain",
    reply: "",
    knownsAndUnknowns: null,
    goalDimensions: [],
    recommendations: [],
    explanations: [],
    navigateTo: null,
    preferenceSuggestions: [],
    clarifyingQuestion: null,
    filtered: [],
    validationNotes: [],
    provenance: { source: "ai", model: "gemma-test", indicator: "connected", route: "model_first", modelCallCount: 2 },
    ...partial,
  } as AssistantResponse;
}

function showChat(res: AssistantResponse, game: "cs2" | "valorant" = "cs2") {
  seed({ chat: { [game]: [{ id: "m1", role: "assistant", runId: "r1", createdAt: NOW, response: res }] } });
  return render(<Chat game={game} />);
}

const explanation = (settingId: string, label: string, extra: Partial<Explanation> = {}): Explanation => ({
  settingId,
  label,
  path: `Video > ${label}`,
  tabId: "video",
  subtabId: "graphics",
  explanation: `${label} explained.`,
  catalogDescription: `${label} catalogue description.`,
  tradeoffs: `${label} trade-off.`,
  sourceURL: "https://example.org",
  verificationStatus: "verified-official-doc",
  source: "catalogue",
  ...extra,
});

describe("concise primary answer with optional Details", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    seed();
  });

  it("gives a setting explanation one canonical link and puts mechanism and trade-offs behind Details", () => {
    const ao = explanation("cs2.video.ambient_occlusion", "Ambient Occlusion");
    showChat(response({
      reply: "Ambient Occlusion adds contact shading for depth.",
      explanations: [ao],
      // The same setting is also the navigation target: it must not produce a second button.
      navigateTo: { settingId: ao.settingId, label: ao.label, path: ao.path, tabId: "video", subtabId: "graphics" },
    }));
    expect(screen.getAllByRole("button", { name: /show/i })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Show in settings" })).toBeInTheDocument();
    const details = screen.getByText("Details").closest("details")!;
    expect(within(details).getByText("Ambient Occlusion catalogue description.")).toBeInTheDocument();
    expect(within(details).getByText("Ambient Occlusion trade-off.")).toBeInTheDocument();
    expect(details).not.toHaveAttribute("open");
  });

  it("does not repeat reply text inside Details, and drops an empty Details block", () => {
    const dyn = explanation("cs2.video.dynamic_shadows", "Dynamic Shadows");
    showChat(response({
      reply: "Dynamic Shadows catalogue description. Dynamic Shadows trade-off. Dynamic Shadows explained.",
      explanations: [dyn],
    }));
    expect(screen.queryByText("Details")).toBeNull();
    expect(screen.getAllByText(/Dynamic Shadows catalogue description/)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Show in settings" })).toHaveLength(1);
  });

  it("keeps a contrastive pair as two explanations with one link each and no standalone duplicate link", () => {
    const ao = explanation("cs2.video.ambient_occlusion", "Ambient Occlusion");
    const dyn = explanation("cs2.video.dynamic_shadows", "Dynamic Shadows");
    showChat(response({
      reply: "Ambient Occlusion shades contacts and crevices. Dynamic Shadows decides which light sources make players cast shadows.",
      explanations: [ao, dyn],
      navigateTo: { settingId: ao.settingId, label: ao.label, path: ao.path, tabId: "video", subtabId: "graphics" },
    }));
    expect(screen.getAllByRole("button", { name: "Show in settings" })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /^Show Ambient Occlusion/ })).toBeNull();
    expect(screen.getByText(/which light sources make players cast shadows/)).toBeInTheDocument();
  });

  it("shows a navigateTo link alone only when no explanation card already carries it", () => {
    showChat(response({
      reply: "It is under Video.",
      navigateTo: { settingId: "cs2.video.vsync", label: "V-Sync", path: "Video > V-Sync", tabId: "video", subtabId: "graphics" },
    }));
    expect(screen.getAllByRole("button", { name: /^Show/ })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Show V-Sync (Video > V-Sync)" })).toBeInTheDocument();
  });

  it("keeps verification and source diagnostics out of the participant view but in the experimenter view", () => {
    const ao = explanation("cs2.video.ambient_occlusion", "Ambient Occlusion");
    const res = response({ reply: "Short answer.", explanations: [ao], validationNotes: ["Removed an unsupported claim."], filtered: [{ kind: "x", reason: "y" }] });
    const view = showChat(res);
    expect(screen.queryByText(/verified-official-doc/)).toBeNull();
    expect(screen.queryByText(/gemma-test/)).toBeNull();
    expect(screen.queryByText(/model_first/)).toBeNull();
    expect(screen.queryByText(/Removed an unsupported claim/)).toBeNull();
    expect(screen.queryByText(/removed by safety checks/)).toBeNull();
    view.unmount();
    seed({ experimenterMode: true, chat: { cs2: [{ id: "m1", role: "assistant", runId: "r1", createdAt: NOW, response: res }] } });
    render(<Chat game="cs2" />);
    expect(screen.getByText(/verified-official-doc/)).toBeInTheDocument();
    expect(screen.getByText("gemma-test")).toBeInTheDocument();
    expect(screen.getByText("model_first")).toBeInTheDocument();
    expect(screen.getByText(/Removed an unsupported claim/)).toBeInTheDocument();
  });

  it("still labels offline fallback honestly for participants", () => {
    showChat(response({ reply: "Basic answer.", provenance: { source: "fallback", model: null, indicator: "fallback", route: "offline_rules" } }));
    expect(screen.getByText("Offline rules")).toBeInTheDocument();
  });
});

const sensitivityCard = (extra: Partial<CrossGameComparison> = {}): CrossGameComparison => ({
  id: "cg_sens",
  topic: "Mouse Sensitivity",
  relationship: "similar_with_differences",
  relationshipLabel: "Approximate 360° math",
  summary: "Raw numbers differ across engines.",
  differences: "Horizontal FOV differs.",
  safetyNote: "Sensitivities are personal; inspect manually.",
  proposable: true,
  sourceGame: "valorant",
  targetGame: "cs2",
  targetNavigateGame: "cs2",
  targetNavigateId: "cs2.kbmouse.mouse_sensitivity",
  valorantSettings: [],
  cs2Settings: [{ settingId: "cs2.kbmouse.mouse_sensitivity", game: "cs2", label: "Mouse Sensitivity", path: "x", controlType: "slider", aiProposable: true, currentValue: 1.25, currentDisplay: "1.25" }],
  sensitivityConversion: {
    convertible: true, sourceGame: "valorant", targetGame: "cs2", sourceValue: 0.35, convertedValue: 1.11,
    formula: "0.35 × (0.07 / 0.022) ≈ 1.11",
    assumptions: ["Assumes identical mouse DPI/polling rate between games."],
    caveats: ["ADS / scoped multipliers are separate."],
  },
  ...extra,
});

describe("cross-game comparison card", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("leads with source, target and current values; assumptions and formula sit in Details; one link", () => {
    const rec = { settingId: "cs2.kbmouse.mouse_sensitivity" };
    showChat(response({
      reply: "Here is the conversion.",
      crossGameComparisons: [sensitivityCard()],
      recommendations: [rec as never],
      stagedProposalId: "p1",
      stagedCount: 1,
    }));
    const card = screen.getByText("Mouse Sensitivity").closest(".cg-card") as HTMLElement;
    expect(within(card).getByText(/VALORANT 0\.35 → CS2 1\.11/)).toBeInTheDocument();
    expect(within(card).getByText(/Current 1\.25/)).toBeInTheDocument();
    expect(within(card).getByText(/assuming the same mouse DPI and default yaw/)).toBeInTheDocument();
    // Staged: the single Review button lives in the staged banner; the card does not repeat "review in Changes".
    expect(screen.queryByText(/Review the suggested value/)).toBeNull();
    expect(screen.queryByText(/Not staged/)).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Review 1 change/ })).toHaveLength(1);
    const details = within(card).getByText("Details").closest("details")!;
    expect(within(details).getByText(/0\.35 × \(0\.07 \/ 0\.022\)/)).toBeInTheDocument();
    expect(within(details).getByText(/ADS \/ scoped multipliers/)).toBeInTheDocument();
    expect(within(card).getAllByRole("button")).toHaveLength(1);
    // The comparison targets the game the chat is already in, so the link needs no game name.
    expect(within(card).getByRole("button", { name: "Show in settings" })).toBeInTheDocument();
  });

  it("tells the player the manual step when nothing is staged, and says when the live value already matches", () => {
    const view = showChat(response({ reply: "Estimate below.", crossGameComparisons: [sensitivityCard()] }));
    expect(screen.getByText(/Not staged — enter it yourself/)).toBeInTheDocument();
    view.unmount();
    const matching = sensitivityCard({
      cs2Settings: [{ ...sensitivityCard().cs2Settings[0], currentValue: 1.11, currentDisplay: "1.11" }],
    });
    showChat(response({ reply: "Estimate below.", crossGameComparisons: [matching] }));
    expect(screen.getByText(/Current 1\.11 \(already matches\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Not staged/)).toBeNull();
  });

  it("does not repeat comparison summary, differences or safety text the reply already says", () => {
    const comparison = sensitivityCard({ sensitivityConversion: undefined, proposable: false });
    showChat(response({
      reply: `${comparison.summary} ${comparison.differences} ${comparison.safetyNote}`,
      crossGameComparisons: [comparison],
    }));
    expect(screen.getAllByText(/Raw numbers differ across engines/)).toHaveLength(1);
    expect(screen.getAllByText(/Horizontal FOV differs/)).toHaveLength(1);
    expect(screen.getAllByText(/Sensitivities are personal/)).toHaveLength(1);
  });

  it("hides the relationship diagnostic label from participants only", () => {
    const res = response({ reply: "Compare.", crossGameComparisons: [sensitivityCard({ sensitivityConversion: undefined })] });
    const view = showChat(res);
    expect(screen.queryByText("Approximate 360° math")).toBeNull();
    view.unmount();
    seed({ experimenterMode: true, chat: { cs2: [{ id: "m1", role: "assistant", runId: "r1", createdAt: NOW, response: res }] } });
    render(<Chat game="cs2" />);
    expect(screen.getByText("Approximate 360° math")).toBeInTheDocument();
  });
});

const card: CardModel = {
  key: "c1",
  label: "Anti-Aliasing",
  path: "Video > Graphics Quality > Anti-Aliasing",
  from: "None",
  to: "MSAA 2x",
  whatItDoes: "Smooths jagged edges.",
  whatItDoesSource: "official-doc",
  why: "You asked for clearer edges.",
  whyOrigin: "Catalog goal hint",
  tradeoff: "Costs GPU time.",
  basedOn: ["you chose MSAA in VALORANT"],
  crossGame: false,
  dimensionLabel: "Visibility & clarity",
  verificationStatus: "verified-official-doc",
  sourceURL: "https://example.org",
  provenance: "rules",
  state: "suggested",
};

describe("recommendation card", () => {
  it("leads with the change, one-sentence why and its personal basis, and opens Details on demand", async () => {
    render(<RecommendationCard card={card} onShow={() => undefined} onStage={() => undefined} />);
    expect(screen.getByText("You asked for clearer edges.")).toBeInTheDocument();
    expect(screen.getAllByText(/you chose MSAA in VALORANT/)).toHaveLength(1);
    expect(screen.queryByText(/options differ between games/)).toBeNull();
    expect(screen.queryByText("Smooths jagged edges.")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("Smooths jagged edges.")).toBeInTheDocument();
    expect(screen.getByText("Costs GPU time.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Why this?" }));
    expect(screen.getAllByText(/you chose MSAA in VALORANT/)).toHaveLength(1);
    expect(screen.queryByText(/Nothing changes automatically/)).toBeNull();
    expect(screen.getAllByRole("button", { name: "Show in settings" })).toHaveLength(1);
  });

  it("shows the leading evidence once and keeps the rest available", async () => {
    render(<RecommendationCard card={{
      ...card,
      why: "You asked for clearer edges.",
      basedOn: ["you asked for clearer edges", ...card.basedOn, ...card.basedOn,
        "you raised Texture Quality", "you inspected Texture Filtering"],
      dimensionLabel: null,
    }} onShow={() => undefined} />);
    expect(screen.getAllByText(/you asked for clearer edges/i)).toHaveLength(1);
    expect(screen.getAllByText(/you chose MSAA in VALORANT/)).toHaveLength(1);
    expect(screen.getByText(/you raised Texture Quality/)).toBeInTheDocument();
    expect(screen.queryByText("you inspected Texture Filtering")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Why this?" }));
    expect(screen.getByText("you inspected Texture Filtering")).toBeInTheDocument();
  });

  it("hides origin and verification diagnostics from participants and shows them to the experimenter", async () => {
    const view = render(<RecommendationCard card={card} onShow={() => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.queryByText("Catalog goal hint")).toBeNull();
    expect(screen.queryByText(/official-doc/)).toBeNull();
    view.unmount();
    render(<RecommendationCard card={card} onShow={() => undefined} diagnostics />);
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getAllByText("Catalog goal hint").length).toBeGreaterThan(0);
    expect(screen.getByText(/Verified/i)).toBeInTheDocument();
  });

  it("omits the Why this? toggle when it would add nothing new", () => {
    render(<RecommendationCard card={{ ...card, dimensionLabel: null, basedOn: [] }} onShow={() => undefined} />);
    expect(screen.queryByRole("button", { name: "Why this?" })).toBeNull();
  });
});

function profile(extra: Partial<Profile> = {}): Profile {
  return {
    preferences: [],
    personalFacts: [],
    personalFactTypes: [],
    sessionGoals: { valorant: [], cs2: [] },
    conflicts: { valorant: [], cs2: [] },
    context: { valorant: null, cs2: null },
    evidence: [],
    dimensions: [{ id: "performance", label: "Framerate & performance" }, { id: "visibility", label: "Visibility & clarity" }],
    ...extra,
  } as Profile;
}

describe("My Priorities / System Understanding", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    seed({ session: { ...session("adaptive"), selectedGame: "valorant" } });
  });

  it("shows one short empty state per section and never demands manual setup", () => {
    useAppStore.setState({ profile: profile() });
    render(<PreferencesPanel game="valorant" />);
    expect(screen.getByText(/No active goal/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing yet\. Changes you make/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing saved yet/)).toBeInTheDocument();
    // Manual population stays optional and collapsed.
    expect(screen.getByText("Add or edit manually").closest("details")).not.toHaveAttribute("open");
  });

  it("labels objectives by scope and lets each be removed", async () => {
    const removePref = vi.spyOn(api, "removePreference").mockResolvedValue({ ok: true });
    vi.spyOn(api, "profile").mockResolvedValue(profile());
    vi.spyOn(api, "proposals").mockResolvedValue([]);
    vi.spyOn(api, "thread").mockResolvedValue([]);
    vi.spyOn(api, "relevantNow").mockResolvedValue({ game: "valorant", items: [], trigger: null, createdAt: null, updateAvailable: false });
    const base = { game: null, originGame: "valorant" as const, note: null, createdAt: NOW, evidence: [] };
    useAppStore.setState({
      profile: profile({
        sessionGoals: { valorant: [{ id: "g1", text: "smoother FPS", dimensions: ["performance"], source: "chat", createdAt: NOW }], cs2: [] },
        preferences: [
          { ...base, id: "p_s", dimension: "performance", dimensionLabel: "Framerate & performance", direction: "prioritize", scope: "session", source: "chat_confirmed" },
          { ...base, id: "p_d", dimension: "visibility", dimensionLabel: "Visibility & clarity", direction: "prioritize", scope: "durable", source: "chat_explicit" },
        ],
      }),
    });
    render(<PreferencesPanel game="valorant" />);
    expect(screen.getAllByText("This session")).toHaveLength(2); // the goal and the session priority
    expect(screen.getByText(/Lasting · all games/)).toBeInTheDocument();
    const durable = within(screen.getByRole("region", { name: "What you asked me to remember" })).getByText(/Lasting · all games/).closest(".pref-item") as HTMLElement;
    await userEvent.click(within(durable).getByRole("button", { name: "remove" }));
    expect(removePref).toHaveBeenCalledWith("p_d");
  });

  it("presents behavioural observations as tentative with their source, collapses extras, and never offers to save them", async () => {
    const setting = (n: number) => ({
      settingId: `val.s${n}`, game: "valorant" as const, label: `Setting ${n}`, path: "x", controlType: "toggle", value: n, display: `${n}`,
      sourceKind: "user_manual", sourceLabel: "Set manually by you", deliberate: true, matchesDefault: false,
    });
    useAppStore.setState({
      profile: profile({
        observed: {
          keySettings: [1, 2, 3, 4, 5].map(setting),
          recentActions: [{ batchId: "b1", game: "valorant", source: "manual", label: "Material Quality", count: 1, createdAt: NOW, summary: "You changed Material Quality in VALORANT" }],
          tentativeSignals: [{ dimension: "performance", dimensionLabel: "Framerate & performance", tentative: true, game: "valorant",
            explanation: "Tentative pattern (not saved): you manually chose Material Quality (Low) in this session." }],
          discrepancies: [],
          crossGameEvidence: { weakInspections: [
            { settingId: "val.s9", label: "Anisotropic Filtering", game: "valorant", strength: "weak", sourceKind: "study_setting_inspection", count: 2 },
            { settingId: "val.legacy", strength: "weak", sourceKind: "discover_inspection" }, // legacy: no label, not describable
          ] },
        },
      }),
    });
    render(<PreferencesPanel game="valorant" />);
    expect(screen.getByText(/You viewed Anisotropic Filtering in VALORANT \(2 times\)/)).toBeInTheDocument();
    expect(screen.getByText("Looked at only — not a preference")).toBeInTheDocument();
    expect(screen.queryByText(/val\.legacy/)).toBeNull();
    expect(screen.getByText("Tentative — not saved")).toBeInTheDocument();
    expect(screen.getByText(/from your manual edits in VALORANT/)).toBeInTheDocument();
    // The chip says "not saved", so the backend's repeated prefix is stripped from the sentence.
    expect(screen.getByText("you manually chose Material Quality (Low) in this session.")).toBeInTheDocument();
    expect(screen.getByText("Setting 3")).toBeInTheDocument();
    expect(screen.getByText("More observed settings (2)").closest("details")).not.toHaveAttribute("open");
    expect(screen.getByText(/You changed Material Quality in VALORANT/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "What I have noticed" })).queryByRole("button", { name: /save/i })).toBeNull();
  });

  it("lets a confirmed fact be corrected in place, replacing the value for the same game", async () => {
    const add = vi.spyOn(api, "addPersonalFact").mockResolvedValue({ id: "pf_new" });
    vi.spyOn(api, "profile").mockResolvedValue(profile());
    vi.spyOn(api, "proposals").mockResolvedValue([]);
    vi.spyOn(api, "thread").mockResolvedValue([]);
    vi.spyOn(api, "relevantNow").mockResolvedValue({ game: "valorant", items: [], trigger: null, createdAt: null, updateAvailable: false });
    useAppStore.setState({
      profile: profile({
        personalFacts: [{ id: "pf1", factKey: "push_to_talk_key", label: "Push-to-Talk key", valueText: "V", originGame: "valorant", sourceSettingId: null, source: "chat_explicit", note: null, createdAt: NOW }],
      }),
    });
    render(<PreferencesPanel game="valorant" />);
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "correct" }));
    const input = screen.getByLabelText("Correct Push-to-Talk key");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // unchanged value
    fireEvent.change(input, { target: { value: "B" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ factKey: "push_to_talk_key", valueText: "B", originGame: "valorant", source: "user_explicit" }));
  });
});
