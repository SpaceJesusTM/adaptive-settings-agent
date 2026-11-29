import { expect, test } from "@playwright/test";
import { api, askAssistant, openExperimenter, openTab, row, rowOrder, setup, value } from "./helpers";

test.describe("A. Browse and change manually", () => {
  test("baseline: manual edits survive reload and experimenter can inspect history", async ({ page }) => {
    await setup(page, { condition: "baseline" });
    await expect(page.locator(".assistant")).toHaveCount(0);
    await expect(page.locator(".row-tools")).toHaveCount(0);
    await openTab(page, "Video", "Graphics Quality");
    const bloom = row(page, "val.video.bloom");
    await bloom.getByRole("radio", { name: "Off" }).click();
    await expect(page.locator(".toast").last()).toContainText("Bloom: On → Off");
    expect(await value(page, "valorant", "val.video.bloom")).toBe("off");

    await page.reload();
    await openTab(page, "Video", "Graphics Quality");
    await expect(row(page, "val.video.bloom").getByRole("radio", { name: "Off" })).toHaveAttribute("aria-checked", "true");

    // Approved D7 change: participant baseline hides History and Undo; experimenter diagnostics still use the same history.
    await expect(page.getByRole("button", { name: "History" })).toHaveCount(0);
    await openExperimenter(page);
    await page.getByRole("button", { name: "History" }).click();
    const item = page.locator(".history-item").first();
    await expect(item).toContainText("Manual change");
    await expect(item).toContainText("On → Off");
    await item.getByRole("button", { name: "Undo" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.bloom")).toBe("on");
  });

  test("search takes the user to the canonical row and highlights it", async ({ page }) => {
    await setup(page, { condition: "baseline" });
    await page.getByLabel("Search settings").fill("anti-aliasing");
    await page.getByRole("option", { name: /Anti-Aliasing/ }).first().click();
    const r = row(page, "val.video.anti_aliasing");
    await expect(r).toBeVisible();
    await expect(r).toHaveClass(/is-highlighted/);
    await expect(page.getByRole("tab", { name: /^graphics quality$/i })).toHaveAttribute("aria-selected", "true");
  });

  test("CS2 video edits stay pending until Apply Changes", async ({ page }) => {
    await setup(page, { condition: "baseline", game: "cs2" });
    await openTab(page, "Video", "Advanced Video");
    await row(page, "cs2.video.vsync").getByRole("combobox").selectOption({ label: "Disabled" });
    await expect(page.locator(".cs2-pending-note")).toContainText("1 unapplied change");
    expect(await value(page, "cs2", "cs2.video.vsync")).toBe("1");
    await page.getByRole("button", { name: "Apply Changes" }).click();
    await expect.poll(() => value(page, "cs2", "cs2.video.vsync")).toBe("0");
    await expect(page.locator(".cs2-pending-note")).toHaveCount(0);
  });

  test("selecting a CS2 video preset changes its member settings together", async ({ page }) => {
    await setup(page, { condition: "baseline", game: "cs2" });
    await openTab(page, "Video", "Advanced Video");
    await row(page, "cs2.video.video_preset").getByRole("combobox").selectOption({ label: "Low" });
    await expect(row(page, "cs2.video.msaa").getByRole("combobox")).toHaveValue("0");
    await page.getByRole("button", { name: "Apply Changes" }).click();
    await expect.poll(() => value(page, "cs2", "cs2.video.global_shadow_quality")).toBe("0");
  });
});

test.describe("Condition parity & participant vs experimenter presentation", () => {
  test("participant default hides A/B switcher, Study controls, Trace and model IDs", async ({ page }) => {
    await setup(page, { condition: "adaptive", aiMode: "fallback" });
    await expect(page.locator(".sb-sim-pill")).toBeVisible();
    await expect(page.getByRole("button", { name: "B · Adaptive" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Study controls" })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "Trace" })).toHaveCount(0);
    await expect(page.getByText(/Assistant offline — using basic suggestions/)).toBeVisible();

    await openExperimenter(page);
    await expect(page.getByRole("button", { name: "B · Adaptive" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Study controls" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Trace" })).toBeVisible();
  });

  for (const [game, tab, sub] of [
    ["valorant", "Video", "Graphics Quality"],
    ["cs2", "Video", "Advanced Video"],
  ] as const) {
    test(`${game}: identical canonical rows in both conditions`, async ({ page }) => {
      await setup(page, { condition: "baseline", game });
      await openTab(page, tab, sub);
      const baseline = await rowOrder(page);
      await openExperimenter(page);
      await page.getByRole("button", { name: "B · Adaptive" }).click();
      await expect(page.locator(".assistant")).toBeVisible();
      await openTab(page, tab, sub);
      expect(await rowOrder(page)).toEqual(baseline);
    });
  }
});

test.describe("B/D. Auto-staging, Adaptive Workspace, Pinned direct edits & Comprehensive setup", () => {
  test("chat auto-stages requested changes to Changes without applying; Apply and Undo work", async ({ page }) => {
    await setup(page, { condition: "adaptive", aiMode: "fallback" });
    const before = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    await askAssistant(page, "I'm getting frame drops in VALORANT and want smoother competitive play. What should I change?");

    const msg = page.locator(".msg-assistant").last();
    await expect(msg.locator(".msg-prov")).toHaveText("Offline rules");
    await expect(msg.locator(".msg-staged-banner")).toContainText("ready to review — nothing has been applied");

    // Invariant: auto-stage does not modify actual stored values
    const afterStage = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    expect(afterStage.values).toEqual(before.values);

    // Clicking Review N changes opens Workspace -> Changes
    await msg.getByRole("button", { name: /^Review \d+ changes?$/ }).click();
    await expect(page.locator(".aw-workspace.is-open .tray-item").first()).toBeVisible();

    await page.getByRole("button", { name: /^Apply selected changes/ }).click();
    await expect(page.locator(".toast").last()).toContainText("Applied");

    await page.getByRole("button", { name: "History" }).click();
    const item = page.locator(".history-item").first();
    await expect(item).toContainText("Fallback suggestion · user applied");
    await item.getByRole("button", { name: "Undo" }).click();
    await expect.poll(async () => {
      const now = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
      return Object.keys(before.values).every((k) => now.values[k]?.value === before.values[k].value);
    }).toBe(true);
  });

  test("comprehensive fresh-install setup stages >8 grouped changes across categories and applies cleanly", async ({ page }) => {
    await setup(page, { scenario: "fresh_install_comprehensive", condition: "adaptive", game: "cs2", aiMode: "fallback" });
    await askAssistant(page, "I just installed CS2; configure everything for competitive FPS and clarity.");

    const msg = page.locator(".msg-assistant").last();
    await expect(msg.locator(".msg-staged-banner")).toContainText(/\d+ changes ready to review/);
    await msg.getByRole("button", { name: /^Review \d+ changes?$/ }).click();

    await expect(page.locator(".aw-workspace .tray-section-group")).toHaveCount(3);
    const itemsCount = await page.locator(".aw-workspace .tray-item").count();
    expect(itemsCount).toBeGreaterThanOrEqual(12);

    await page.getByRole("button", { name: /^Apply selected changes/ }).click();
    await expect(page.locator(".toast").last()).toContainText(/Applied \d+ change/);
    expect(await value(page, "cs2", "cs2.video.vsync")).toBe("0");
    expect(await value(page, "cs2", "cs2.audio.eq_profile")).toBe("1");
  });

  test("Pinned allows direct manual edits (even when AI-locked), syncs with menu & undo, and guards CS2 Video drafts", async ({ page }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });
    await openTab(page, "Video", "Graphics Quality");
    const vsync = row(page, "val.video.vsync");
    await vsync.hover();
    await vsync.getByRole("button", { name: /Pin VSync/ }).click();
    await vsync.getByRole("button", { name: /Lock VSync/ }).click();

    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Pinned/ }).click();
    const pinnedRow = page.locator('[data-pinned-id="val.video.vsync"]');
    await expect(pinnedRow).toContainText("AI locked");
    await pinnedRow.getByRole("radio", { name: "Off" }).click();
    await expect(pinnedRow).toContainText("Saved");
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("off");
    expect(await api<unknown[]>(page, "/api/games/valorant/proposals")).toHaveLength(0);

    await pinnedRow.getByRole("button", { name: "Undo" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("on");
  });

  test("a locked setting is never suggested and cannot be applied through a proposal", async ({ page }) => {
    await setup(page, { condition: "adaptive", aiMode: "fallback" });
    await openTab(page, "Video", "Graphics Quality");
    const vsync = row(page, "val.video.vsync");
    await vsync.hover();
    await vsync.getByRole("button", { name: /Lock VSync/ }).click();
    await askAssistant(page, "I want lower input latency.");
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await expect(page.locator(".aw-workspace .tray-item", { hasText: "VSync" })).toHaveCount(0);
    const prop = await api<{ status: string; items: { status: string }[] }>(page, "/api/proposals", "POST",
      { game: "valorant", source: "ai", items: [{ settingId: "val.video.vsync", proposedValue: "off" }] });
    expect(prop.items[0].status).toBe("blocked");
    expect(await value(page, "valorant", "val.video.vsync")).toBe("on");
  });

  test("preference correction is only saved after confirmation, with the chosen scope", async ({ page }) => {
    await setup(page, { condition: "adaptive", aiMode: "fallback" });
    await askAssistant(page, "I prefer visibility over visual effects, just for today.");
    const suggestion = page.locator(".pref-suggest").last();
    await expect(suggestion).toBeVisible();
    let profile = await api<{ preferences: unknown[] }>(page, "/api/profile");
    expect(profile.preferences).toHaveLength(0);
    await suggestion.getByRole("button", { name: "Save preference" }).click();
    await expect.poll(async () => (await api<{ preferences: { scope: string }[] }>(page, "/api/profile")).preferences.length).toBe(1);
    profile = await api<{ preferences: { scope: string }[] }>(page, "/api/profile");
    expect((profile.preferences[0] as { scope: string }).scope).toBe("session");
  });

  test("detached ?view=workspace loads independently, fills window height without footer bleed, hides main panels exclusively, and restores on close without reload", async ({
    page,
    context,
  }) => {
    await setup(page, { scenario: "fresh_install_comprehensive", condition: "adaptive", game: "valorant", aiMode: "fallback" });
    await expect(page.locator(".assistant")).toBeVisible();
    const detached = await context.newPage();
    await detached.setViewportSize({ width: 1280, height: 800 });
    await detached.goto("/?view=workspace&game=valorant");
    await expect(detached.locator(".standalone-shell")).toBeVisible();

    // Exclusive pop-out relocation: main window hides docked Assistant + Workspace and shows pop-out pill + Dock here
    await expect(page.locator(".assistant")).toHaveCount(0);
    await expect(page.locator(".aw-workspace")).toHaveCount(0);
    await expect(page.getByText(/Workspace popped out/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Dock here" })).toBeVisible();

    await detached.getByLabel("Message the assistant").fill("Configure everything for competitive FPS and clarity.");
    await detached.getByRole("button", { name: "Send" }).click();
    await detached.locator(".msg-assistant").last().waitFor({ timeout: 30_000 });
    await expect(detached.locator(".aw-workspace .tray-item").first()).toBeVisible();

    // Workspace pane uses full window height instead of being capped at 42vh
    const layoutMetrics = await detached.evaluate(() => {
      const body = document.querySelector(".aw-workspace.is-standalone .tray-body") as HTMLElement;
      const actions = document.querySelector(".aw-workspace.is-standalone .tray-actions") as HTMLElement;
      const maxHeight = getComputedStyle(body).maxHeight;
      body.scrollTop = Math.min(200, Math.max(0, body.scrollHeight - body.clientHeight));
      const bodyRect = body.getBoundingClientRect();
      const actionsRect = actions.getBoundingClientRect();
      return {
        maxHeight,
        bodyHeight: bodyRect.height,
        actionsBottom: actionsRect.bottom,
        bodyBottom: bodyRect.bottom,
      };
    });
    expect(layoutMetrics.maxHeight).toBe("none");
    expect(layoutMetrics.bodyHeight).toBeGreaterThan(500);
    expect(Math.abs(layoutMetrics.actionsBottom - layoutMetrics.bodyBottom)).toBeLessThanOrEqual(2);

    // Switching game updates URL ?game= and persists across reload
    await detached.getByRole("group", { name: "Game" }).getByRole("button", { name: "CS2" }).click();
    await expect.poll(() => new URL(detached.url()).searchParams.get("game")).toBe("cs2");
    await detached.reload();
    await expect(detached.getByRole("group", { name: "Game" }).getByRole("button", { name: "CS2" })).toHaveAttribute("aria-pressed", "true");

    // Main window picks up synchronized state
    await page.bringToFront();
    await expect(page.getByRole("group", { name: "Game" }).getByRole("button", { name: "CS2" })).toHaveAttribute("aria-pressed", "true");

    // Closing detached window restores main window Assistant without browser reload
    await detached.close();
    await expect(page.locator(".assistant")).toBeVisible({ timeout: 12_000 });
    await expect(page.getByText(/Workspace popped out/)).toHaveCount(0);
  });
});

test.describe("C/E. Discover & cross-game transfer", () => {
  test("Discover surfaces cross-game suggestions without copying numeric sensitivity values and holds cards across reload", async ({ page }) => {
    await setup(page, { scenario: "valorant_history_new_cs2", condition: "adaptive", game: "cs2", aiMode: "fallback" });
    const before = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/cs2/state");
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();

    const rn = page.locator(".rn");
    await expect(rn.locator(".rec-card").first()).toBeVisible();
    await expect(rn.locator(".rec-basis").first()).toContainText("in VALORANT");
    const labels = await rn.locator(".rec-title strong").allTextContents();
    expect(labels).not.toContain("Mouse Sensitivity");

    await page.reload();
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();
    await expect(page.locator(".rn .rec-title strong")).toHaveCount(labels.length);

    await page.locator(".rn .rec-card").first().getByRole("button", { name: "Prepare for review" }).click();
    await expect(page.locator(".aw-workspace .tray-item").first()).toBeVisible();
    const after = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/cs2/state");
    expect(after.values).toEqual(before.values);
  });

  test("experimenter simulated context event populates Discover", async ({ page }) => {
    await setup(page, { condition: "adaptive", aiMode: "fallback" });
    await openExperimenter(page);
    await page.getByRole("button", { name: "Study controls" }).click();
    await page.getByRole("button", { name: /Frame-rate dips/ }).click();
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();
    await expect(page.locator(".rn-context")).toContainText("Simulated event");
    await expect(page.locator(".rn .rec-card").first()).toBeVisible();
  });
});

test.describe("VALORANT Crosshair & CS2 HUD Edge Positions & New tab", () => {
  test("VALORANT Crosshair profiles, SVG reactive preview, import code & reload persistence", async ({ page }) => {
    await setup(page, { condition: "baseline", game: "valorant" });
    await openTab(page, "Crosshair", "Primary");
    await expect(page.getByTestId("val-crosshair-bar")).toBeVisible();
    await expect(page.getByTestId("val-crosshair-preview")).toBeVisible();

    const dotRow = row(page, "val.crosshair.primary_center_dot");
    await dotRow.getByRole("radio", { name: "On" }).click();
    await expect.poll(() => value(page, "valorant", "val.crosshair.primary_center_dot")).toBe("on");

    await page.getByRole("button", { name: "Import Code" }).click();
    await page.getByRole("textbox", { name: "Crosshair profile code" }).fill("0;P;c;5;h;0;0l;4;0o;2;0a;1;0f;0;1b;0");
    await page.getByLabel("Imported profile name").fill("Pro Cyan");
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect.poll(() => value(page, "valorant", "val.crosshair.primary_color")).toBe("cyan");

    await page.reload();
    await openTab(page, "Crosshair", "Primary");
    await expect(row(page, "val.crosshair.primary_color").getByRole("combobox")).toHaveValue("cyan");
  });

  test("CS2 Video → HUD Edge Positions live safezone preview saves via Done separately from Video Apply Changes", async ({ page }) => {
    await setup(page, { condition: "baseline", game: "cs2" });
    // Stage an unapplied Video change first
    await openTab(page, "Video", "Advanced Video");
    await row(page, "cs2.video.vsync").getByRole("combobox").selectOption({ label: "Disabled" });
    await expect(page.locator(".cs2-pending-note")).toContainText("1 unapplied change");

    // Open HUD Edge Positions -> live preview updates -> Done saves immediately without applying V-Sync!
    await openTab(page, "Video", "HUD Edge Positions");
    await expect(page.getByTestId("cs2-hud-edge-editor")).toBeVisible();
    await page.getByLabel("Horizontal Adjustment").fill("0.70");
    await expect(page.getByTestId("cs2-hud-safezone")).toHaveAttribute("style", /inset:\s*0%\s*15%|left:\s*15/);
    await page.getByRole("button", { name: "Done" }).click();
    await expect.poll(() => value(page, "cs2", "cs2.video.hud_edge_x")).toBe(0.7);
    expect(await value(page, "cs2", "cs2.video.vsync")).toBe("1");

    // Switching back to Video -> Advanced Video shows the unapplied V-Sync draft still pending
    await openTab(page, "Video", "Advanced Video");
    await expect(page.locator(".cs2-pending-note")).toContainText("1 unapplied change");

    // New tab works cleanly
    await page.getByRole("tab", { name: "New" }).click();
    await expect(page.getByTestId("cs2-promoted-tab")).toBeVisible();
  });
});

test.describe("Final HCI Pass journeys: History provenance, Aligned review, My Priorities, Adaptive Onboarding & Cross-Game Helper", () => {
  test("History displays truthful provenance + live state + safe Review & restage without silent apply", async ({ page }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });
    await askAssistant(page, "I want lower input latency.");
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await expect(page.locator(".aw-workspace .tray-item").first()).toBeVisible();
    await page.getByRole("button", { name: /Apply selected changes/ }).click();
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("off");

    // Manual override makes the AI batch partially superseded ("Changed since" + "(now On)")
    await openTab(page, "Video", "Graphics Quality");
    await row(page, "val.video.vsync").getByRole("radio", { name: "On" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("on");

    await page.getByRole("button", { name: "History" }).click();
    const items = page.locator(".history-item");
    await expect(items.nth(0)).toContainText("Manual edit — no assistant rationale was recorded.");
    await expect(items.nth(1)).toContainText("Original request:");
    await expect(items.nth(1)).toContainText("Changed since");
    await expect(items.nth(1)).toContainText("(now On)");

    await items.nth(1).getByRole("button", { name: "Why suggested & trade-offs" }).click();
    await expect(items.nth(1).locator(".history-why-list")).toBeVisible();

    // Review & restage creates an editable draft without changing VSync yet
    await items.nth(1).getByRole("button", { name: "Review & restage" }).click();
    await expect(page.locator(".aw-workspace .tray-proposal")).toContainText("Restaged from history");
    expect(await value(page, "valorant", "val.video.vsync")).toBe("on");
  });

  test("well_configured_competitive surfaces already-aligned settings and makes zero forced changes", async ({ page }) => {
    await setup(page, { scenario: "well_configured_competitive", condition: "adaptive", game: "valorant", aiMode: "fallback" });
    const before = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    await askAssistant(page, "Configure everything for competitive FPS and clarity.");
    await expect(page.locator(".msg-aligned-box")).toBeVisible();
    await expect(page.locator(".msg-aligned-box")).toContainText("No changes needed to apply");
    await expect(page.locator(".msg-aligned-box").getByRole("button", { name: "Show in settings" }).first()).toBeVisible();
    const after = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    expect(after.values).toEqual(before.values);
  });

  test("System Understanding displays 3 sections without upfront setup and supports secondary manual note capture", async ({ page }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });
    const before = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    await page.getByRole("tab", { name: "My Priorities" }).click();

    await expect(page.getByText("System Understanding")).toBeVisible();
    await expect(page.getByText(/Current goal · VALORANT/)).toBeVisible();
    await expect(page.getByText(/What I've noticed automatically/)).toBeVisible();
    await expect(page.getByText(/What you've asked me to remember/)).toBeVisible();

    await page.getByText("Add or edit manually").click();
    await page.getByLabel("Personal setup type").selectOption("push_to_talk_key");
    await page.getByLabel("Personal setup value").fill("V");
    await page.getByRole("button", { name: "Save note" }).click();
    await expect(page.locator(".prefs .pref-item", { hasText: "Push-to-talk key" })).toContainText("V");

    await page.reload();
    await page.getByRole("tab", { name: "My Priorities" }).click();
    await expect(page.locator(".prefs .pref-item", { hasText: "Push-to-talk key" })).toContainText("V");
    const after = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/valorant/state");
    expect(after.values).toEqual(before.values);
  });

  test("valorant_onboarding_to_cs2 surfaces inspect-only onboarding cards, persists completion across games, and triggers VSync-Off companion follow-up", async ({
    page,
  }) => {
    await setup(page, { scenario: "valorant_onboarding_to_cs2", condition: "adaptive", game: "cs2", aiMode: "fallback" });
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();

    const rn = page.locator(".rn");
    await expect(rn).toContainText("Getting started in CS2");
    await expect(rn.locator(".chip", { hasText: "Manual control" }).first()).toBeVisible();
    await expect(rn.getByRole("button", { name: "Mark checked" }).first()).toBeVisible();

    // Mark the first inspect card checked and confirm completion persists across game switch
    const onboarding = rn.locator(".rn-group").filter({ hasText: "Getting started in CS2" });
    const remainingChecks = await onboarding.locator(".rec-card").count() - 1;
    const firstCard = onboarding.locator(".rec-card").first();
    const cardName = await firstCard.getAttribute("aria-label");
    const checkedLabel = await firstCard.locator(".rec-title strong").textContent();
    await firstCard.getByRole("button", { name: "Mark checked" }).click();
    // Completed Discover checks move to History and leave the active list.
    await expect(rn.getByRole("article", { name: cardName! })).toHaveCount(0);
    await expect(rn.locator(".rn-count")).toHaveText("3");
    await page.getByRole("button", { name: "History", exact: true }).click();
    const checkedHistory = page.locator(".history-item").filter({ hasText: checkedLabel! }).first();
    await expect(checkedHistory).toContainText("Checked in Discover");
    await checkedHistory.getByText("Review / Revisit").click();
    await expect(checkedHistory.getByText(/At inspection/)).toBeVisible();
    await expect(checkedHistory.getByText(/Current value/)).toBeVisible();
    await expect(checkedHistory.getByRole("button", { name: /Undo|restage/i })).toHaveCount(0);
    await page.getByRole("button", { name: "Close history" }).click();

    await page.getByRole("group", { name: "Game" }).getByRole("button", { name: "VALORANT" }).click();
    await page.getByRole("group", { name: "Game" }).getByRole("button", { name: "CS2" }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();
    await expect(rn.getByRole("article", { name: cardName! })).toHaveCount(0);
    // Switching games can produce additional cross-game suggestions. The remaining onboarding checks persist.
    await expect(onboarding.locator(".rec-card")).toHaveCount(remainingChecks);
    await expect(rn.locator(".rn-count")).toHaveText(String(await rn.locator(".rec-card").count()));

    // Mark remaining onboarding cards checked -> Revisit first-time checks appears
    const markBtns = rn.getByRole("button", { name: "Mark checked" });
    while ((await markBtns.count()) > 0) {
      const beforeCount = await markBtns.count();
      await markBtns.first().click();
      await expect(markBtns).toHaveCount(beforeCount - 1);
    }
    await expect(rn.getByRole("button", { name: "Revisit first-time checks" })).toBeVisible();

    // Turning VSync Off manually in VALORANT (default scenario where Reflex is Off) triggers a companion follow-up in Discover
    await setup(page, { scenario: "default", condition: "adaptive", game: "valorant", aiMode: "fallback" });
    await openTab(page, "Video", "Graphics Quality");
    await row(page, "val.video.vsync").getByRole("radio", { name: "Off" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("off");
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await page.getByRole("tab", { name: /^Discover/ }).click();
    const valRn = page.locator(".rn");
    const refreshBtn = valRn.getByRole("button", { name: "Refresh" });
    if (await refreshBtn.isVisible()) await refreshBtn.click();
    await expect(valRn).toContainText("Something worth checking after your recent change");
    await expect(valRn).toContainText("NVIDIA Reflex Low Latency");
  });

  test("Grounded cross-game comparison answers push-to-talk and 360° sensitivity 0.35 -> 1.11 without mutating settings", async ({ page }) => {
    await setup(page, { scenario: "valorant_onboarding_to_cs2", condition: "adaptive", game: "cs2", aiMode: "fallback" });
    const before = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/cs2/state");
    await askAssistant(page, "What is the CS2 equivalent of VALORANT push-to-talk and what is 0.35 VALORANT sensitivity in CS2?");

    const cgList = page.locator(".cg-list");
    await expect(cgList).toBeVisible();
    await expect(cgList).toContainText("1.11");
    await expect(cgList).toContainText("Hipfire");
    await expect(cgList.getByRole("button", { name: "Show in settings" }).first()).toBeVisible();

    const after = await api<{ values: Record<string, { value: unknown }> }>(page, "/api/games/cs2/state");
    expect(after.values).toEqual(before.values);
  });
});

test.describe("Autonomy, Adaptivity & Coherence Pass journeys", () => {
  test("zero-config manual edits reflect in What I've noticed; goal shift flags outdated draft; explicit memory supports 1-click Undo", async ({
    page,
  }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });

    // Manual edit automatically updates What I've noticed without manual setup
    await openTab(page, "Video", "Graphics Quality");
    await row(page, "val.video.bloom").getByRole("radio", { name: "Off" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.bloom")).toBe("off");
    await page.getByRole("tab", { name: "My Priorities" }).click();
    await expect(page.locator(".su-tentative-list")).toContainText("Tentative — not saved");

    // Competitive goal stages a proposal; goal shift to visual quality flags freshness banner
    await page.getByRole("tab", { name: "Chat" }).click();
    await askAssistant(page, "I want higher FPS and lower input lag.");
    await page.getByRole("banner").getByRole("button", { name: /^Workspace/ }).click();
    await expect(page.locator(".aw-workspace .tray-item").first()).toBeVisible();

    await askAssistant(page, "Actually today I care more about visual quality.");
    await expect(page.locator(".tray-freshness-banner")).toContainText("Prepared for an earlier goal");

    // Speculative remark & neutral explain must not wipe the new visual_quality goal
    await askAssistant(page, "I might try lowering latency later");
    await askAssistant(page, "What does V-Sync do?");
    const prof = await api<{ sessionGoals: { valorant: { dimensions: string[] }[] } }>(page, "/api/profile?game=valorant");
    expect(prof.sessionGoals.valorant[0].dimensions).toContain("visual_quality");

    // Explicit memory instruction shows Saved pill + 1-click Undo removes it cleanly
    await askAssistant(page, "Remember that I prefer V for push-to-talk in VALORANT");
    const memPill = page.locator(".msg-memory-pill").last();
    await expect(memPill).toContainText(/Push-to-talk key \(VALORANT\): V/i);
    await memPill.getByRole("button", { name: "Undo" }).click();
    await expect(memPill).toContainText("Removed from System Understanding");
  });

  test("directional VALORANT -> CS2 sensitivity conversion works from VALORANT view using live observed sensitivity", async ({
    page,
  }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });
    await openTab(page, "General");
    const sensInput = row(page, "val.general.sensitivity_aim").getByRole("textbox");
    await sensInput.fill("0.4");
    await sensInput.press("Enter");
    await expect.poll(() => value(page, "valorant", "val.general.sensitivity_aim")).toBe(0.4);

    await askAssistant(page, "What CS2 sensitivity matches my VALORANT sensitivity?");
    const cgCard = page.locator(".cg-card").last();
    await expect(cgCard).toContainText("VALORANT → CS2");
    await expect(cgCard).toContainText("1.27");
    await cgCard.getByRole("button", { name: "Show in CS2 settings" }).click();

    await expect(page.getByRole("group", { name: "Game" }).getByRole("button", { name: "CS2" })).toHaveAttribute("aria-pressed", "true");
    await expect(row(page, "cs2.kbmouse.mouse_sensitivity")).toHaveClass(/is-highlighted/);
  });

  test("detached ?view=workspace proactively receives Discover updates when VSync changes in main window", async ({
    page,
    context,
  }) => {
    await setup(page, { condition: "adaptive", game: "valorant", aiMode: "fallback" });
    const detached = await context.newPage();
    await detached.setViewportSize({ width: 1280, height: 800 });
    await detached.goto("/?view=workspace&game=valorant");
    await expect(detached.locator(".standalone-shell")).toBeVisible();
    await detached.getByRole("tab", { name: /^Discover/ }).click();

    await openTab(page, "Video", "Graphics Quality");
    await row(page, "val.video.vsync").getByRole("radio", { name: "Off" }).click();
    await expect.poll(() => value(page, "valorant", "val.video.vsync")).toBe("off");

    await expect(detached.locator(".rn")).toContainText("NVIDIA Reflex Low Latency", { timeout: 10_000 });
    await detached.close();
  });
});

test("structured study prepares, resumes and finishes an isolated attempt with UI events", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  const experimenter = { "X-GamePlan-Actor": "experimenter" };
  await page.goto("/");
  await page.getByRole("button", { name: "Experimenter", exact: true }).click();
  const admin = page.getByRole("region", { name: "Participant study" });
  await admin.getByLabel("Participant ID").fill("E2E-P01");
  await admin.getByRole("button", { name: "Create participant" }).click();
  const openParticipant = admin.getByRole("link", { name: "Open participant tasks" });
  await expect(openParticipant).toBeVisible();
  const studyId = new URL((await openParticipant.getAttribute("href"))!, page.url()).searchParams.get("study")!;
  await openParticipant.click();
  await expect(page.getByRole("button", { name: "Experimenter", exact: true })).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator(".study-task-list li")).toHaveCount(8);
  await page.getByRole("button", { name: "Prepare" }).click();
  await expect(page.getByRole("heading", { name: "Personal setup", level: 1 })).toBeVisible();
  const preparedUrl = new URL(page.url());
  const attemptId = preparedUrl.searchParams.get("attempt")!;
  expect(attemptId).toBeTruthy();
  const currentAttempt = async () => (await request.get(`/api/study/attempts/${attemptId}`)).json();
  expect((await currentAttempt()).status).toBe("prepared");
  await expect(page.locator(".game-surface")).toHaveCount(0);
  await page.getByRole("button", { name: "Start task" }).click();
  await expect(page.getByRole("region", { name: "Current task" })).toBeVisible();
  const started = await currentAttempt();
  expect(started.status).toBe("in_progress");
  await page.reload();
  await expect(page.getByRole("region", { name: "Current task" })).toBeVisible();
  expect((await currentAttempt()).startedAt).toBe(started.startedAt);
  await expect(page.getByRole("button", { name: "History" })).toHaveCount(0);
  await openTab(page, "General");
  await openTab(page, "Video", "Graphics Quality");
  const bloom = row(page, "val.video.bloom");
  await bloom.getByText("Bloom", { exact: true }).click();
  const setting = await request.get("/api/games/valorant/state", { headers: { "X-GamePlan-Workspace": attemptId } });
  const initial = (await setting.json()).values["val.video.bloom"].value;
  await bloom.getByRole("radio", { name: initial === "on" ? "Off" : "On" }).click();
  await expect(page.locator(".toast").last()).toContainText("Bloom");
  await page.getByRole("button", { name: "I'm done" }).click();
  expect((await currentAttempt()).status).toBe("in_progress");
  await page.getByRole("button", { name: "Confirm finish" }).click();
  await expect(page.getByRole("heading", { name: "Task finished" })).toBeVisible();
  expect((await currentAttempt()).status).toBe("completed");
  await expect.poll(async () => {
    const exported = await request.get(`/api/study/studies/${studyId}/export`, { headers: experimenter });
    const data = await exported.json();
    return data.events.filter((event: { type: string }) => event.type === "setting_inspected").length;
  }).toBe(1);
  await page.getByRole("link", { name: "Back to study tasks" }).click();
  await expect(page.getByText("1 of 8 tasks finished")).toBeVisible();
  await page.getByRole("link", { name: "Open Free Exploration" }).click();
  await expect(page.locator(".game-surface")).toBeVisible();
  expect(new URL(page.url()).searchParams.get("workspace")).toBe(`free:${studyId}`);
  const studyFree = await request.get("/api/games/valorant/state", { headers: { "X-GamePlan-Workspace": `free:${studyId}` } });
  expect((await studyFree.json()).values["val.video.bloom"].value).toBe(initial);
  expect(errors).toEqual([]);

  // Create completed predecessors without a volume edit, so the recovery probe is genuinely unavailable.
  for (const taskId of ["A2", "A3"]) {
    const prepared = await request.post(`/api/study/studies/${studyId}/tasks/${taskId}/attempts`, { headers: experimenter });
    expect(prepared.ok()).toBe(true);
    const { attemptId: id } = await prepared.json();
    const started = await request.post(`/api/study/attempts/${id}/start`, { data: { clientWindowId: "e2e-fixture" } });
    expect(started.ok()).toBe(true);
    const finished = await request.post(`/api/study/attempts/${id}/finish`, {
      data: { reason: "declared", clientWindowId: "e2e-fixture" },
    });
    expect(finished.ok()).toBe(true);
  }
  await page.getByRole("link", { name: "Back to study tasks" }).click();
  await page.getByRole("button", { name: "Prepare", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("This task needs experimenter help before it can start.");
  await page.getByRole("button", { name: "Experimenter", exact: true }).click();
  await admin.getByLabel("Task", { exact: true }).selectOption("A4");
  await admin.getByLabel("Setup or retry reason").fill("A3 finished without a volume change");
  await admin.getByRole("button", { name: "Mark task unavailable" }).click();
  await expect(admin.getByText("Task marked unavailable.")).toBeVisible();
  const participantStudy = await (await request.get(`/api/study/studies/${studyId}`)).json();
  const recovery = participantStudy.tasks.find((task: { taskId: string }) => task.taskId === "A4");
  expect(recovery).toMatchObject({ status: "unavailable", attempts: [] });
  expect(JSON.stringify(recovery)).not.toContain("A3 finished without a volume change");
  const next = page.getByRole("listitem").filter({ hasText: /Personal setupCS2/ });
  await expect(next.getByRole("button", { name: "Prepare", exact: true })).toBeVisible();

  await admin.getByLabel("Use documented default setup").check();
  await expect(admin.getByLabel("Source attempt override")).toBeDisabled();
  await admin.getByLabel("Setup or retry reason").fill("Use the documented default for an unscored rehearsal");
  const overrideResponse = page.waitForResponse((response) =>
    response.url().includes("/tasks/A4/attempts") && response.request().method() === "POST");
  await admin.getByRole("button", { name: "Prepare retry" }).click();
  const overridden = await overrideResponse;
  expect(overridden.request().postDataJSON().sourceAttemptOverride).toBe(true);
  expect(overridden.ok()).toBe(true);
  expect(await overridden.json()).toMatchObject({ status: "prepared", dependency: { status: "overridden", sourceAttemptIds: [] } });
});

test("docked workspace drag preserves settings, scrolls inside the workspace and restores height", async ({ page }) => {
  await page.setViewportSize({ width: 1120, height: 720 });
  await setup(page, { condition: "adaptive" });
  await page.getByRole("tab", { name: /^Changes/ }).click();
  const separator = page.getByRole("separator", { name: "Resize workspace" });
  const old = Number(await separator.getAttribute("aria-valuenow"));
  const handle = await separator.boundingBox();
  expect(handle).toBeTruthy();
  await page.mouse.move(handle!.x + handle!.width / 2, handle!.y + 4);
  await page.mouse.down();
  await page.mouse.move(handle!.x + handle!.width / 2, handle!.y - 67, { steps: 6 });
  await page.mouse.up();
  const height = Number(await separator.getAttribute("aria-valuenow"));
  expect(height).toBeGreaterThan(old);
  await page.getByRole("tab", { name: /^Pinned/ }).click();
  await page.getByRole("tab", { name: /^Discover/ }).click();
  expect(await page.getByRole("tabpanel", { name: "Workspace discover" }).evaluate((panel) => getComputedStyle(panel).overflowY)).toBe("auto");
  const settings = await page.locator(".game-surface").boundingBox();
  expect(settings!.height).toBeGreaterThan(240);
  await page.getByRole("button", { name: "Collapse Workspace" }).click();
  await page.getByRole("button", { name: "Expand Workspace" }).click();
  await expect(separator).toHaveAttribute("aria-valuenow", String(height));
});

test("detached study workspace uses the attempt header and locks when the main window finishes", async ({ page, request }) => {
  const actor = { "X-GamePlan-Actor": "experimenter" };
  const study = await (await request.post("/api/study/studies", {
    headers: actor, data: { participantId: "E2E-DETACH" },
  })).json();
  const prepare = async (taskId: string) => {
    const response = await request.post(`/api/study/studies/${study.studyId}/tasks/${taskId}/attempts`, { headers: actor });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  const source = await prepare("A1");
  const start = await request.post(`/api/study/attempts/${source.attemptId}/start`, {
    headers: actor, data: { clientWindowId: "e2e-fixture" },
  });
  expect(start.ok()).toBe(true);
  const finish = await request.post(`/api/study/attempts/${source.attemptId}/finish`, {
    headers: actor, data: { reason: "declared", clientWindowId: "e2e-fixture" },
  });
  expect(finish.ok()).toBe(true);
  const attempt = await prepare("B1");
  await page.goto(`/?study=${study.studyId}&attempt=${attempt.attemptId}`);
  await page.getByRole("button", { name: "Start task" }).click();
  const popupPromise = page.waitForEvent("popup");
  await page.getByRole("button", { name: /Pop out/ }).click();
  const popup = await popupPromise;
  await expect(popup.locator(".standalone-shell")).toBeVisible();
  await expect(popup.getByRole("group", { name: "Study condition" })).toHaveCount(0);
  await expect(popup.getByLabel("Scenario", { exact: true })).toHaveCount(0);
  await expect(popup.locator(".starters .starter").first()).toBeVisible();
  expect(new URL(popup.url()).searchParams.get("attempt")).toBe(attempt.attemptId);
  await expect(page.locator(".assistant")).toHaveCount(0);
  const historyResponse = popup.waitForResponse((response) => response.url().includes("/api/games/cs2/history"));
  await popup.getByRole("button", { name: "History", exact: true }).click();
  const timeline = await historyResponse;
  expect(timeline.ok()).toBe(true);
  expect(timeline.request().headers()["x-gameplan-workspace"]).toBe(attempt.attemptId);
  await page.getByRole("button", { name: "I'm done" }).click();
  await page.getByRole("button", { name: "Confirm finish" }).click();
  await expect(page.getByRole("heading", { name: "Task finished" })).toBeVisible();
  await expect(popup.getByRole("heading", { name: "Task finished" })).toBeVisible();
  await expect(popup.getByRole("tab", { name: "Chat" })).toHaveCount(0);
  await popup.close();
});
