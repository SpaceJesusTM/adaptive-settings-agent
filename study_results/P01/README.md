# GamePlan formative pilot — P01 results, analysis and data

Single-participant formative pilot. Run on 2026-11-29 (local time, Windows desktop, RTX 4080 SUPER). Event times in the data are UTC; local = UTC−5. The block A tasks ran 19:10–19:19 local and block B ran 19:31–19:58 local.

This folder contains everything the platform recorded automatically. Questionnaire, comprehension, recognition, navigation-probe, NASA-TLX, rating and interview answers were collected on paper by the facilitator. **They are not in this data yet** (see §7).

Context files:
- Facilitator script: [`../../FINAL_PILOT_STUDY.md`](../../FINAL_PILOT_STUDY.md) (Study Run of Play)
- Deployment, configuration and measurement-validation notes: [`../PILOT_HANDOFF.md`](../PILOT_HANDOFF.md)
- Task definitions: [`../../data/study/protocol_v1.json`](../../data/study/protocol_v1.json)
- Scoring rubric: [`../../data/study/rubric_v1.json`](../../data/study/rubric_v1.json)
- Export format: [`../../docs/audit/study-readiness/EXPORT_SCHEMA.md`](../../docs/audit/study-readiness/EXPORT_SCHEMA.md)
- Researcher worksheet and keys: [`../../docs/audit/study-readiness/RESEARCHER_WORKSHEET.md`](../../docs/audit/study-readiness/RESEARCHER_WORKSHEET.md)

---

## 1. Study design and configuration

- **Within-subjects design with two blocks, in a fixed order:**
  - **Block A (VALORANT):** static baseline menus, with no assistant, Discover or History.
  - **Block B (CS2):** adaptive. Chat assistant, reviewable Changes tray, Discover suggestions and History/undo.
- **Four tasks per block:**
  - 1 Personal setup
  - 2 Goal-based graphics (/8)
  - 3 Exact settings (/4)
  - 4 Recovery: restore the volume from immediately before task 3 (/1)
- **Transfer:** B1 can draw on A1's VALORANT choices (cross-game transfer).
- **No time limits:** time caps were disabled for this pilot (`STUDY_TIME_CAPS=disabled`; manifest `timeCapsEnforced: false`). The facilitator decided when a task ended, and `timed_out` cannot occur.
- **Build:** commit `8c00d77` on `feat/windows-pilot-readiness`.
- **Model:** `gemma4:12b-it-q4_K_M` via local Ollama 0.40.19 (`think=false`, temperature 0.2, ctx 8192, keep-alive 2h).
- **Agent settings:** `AGENT_REASONING_MODE=legacy`, `AGENT_DISCOVERY_POLICY=current`, fast path on.
- **Simulation:** the settings are simulated. No real game performance was measured.

## 2. Data integrity

- **Verifier result:** `scripts/verify_study_export.py study_results/P01/data/gameplan-P01.json study_results/P01 --source .` reports **one error**: "Applied proposal item has no linked commit" (B1).
  - **Cause:** P01 edited 8 AI-suggested items back to the setting's current value, then pressed Apply. The platform correctly wrote nothing for them, but the ledger labels them `applied` / `edited_then_accepted`.
  - **Effect:** none on settings or scores.
  - **For analysis:** treat them as **declined (kept current value)**. `data/proposal_dispositions_corrected.csv` adds that column.
- **Everything else checks out:**
  - All 8 attempts rebuild exactly from their per-attempt databases (`validation.reconstruction`: all match, no event-chain issues).
  - The 744 events (seq 2–745) have no gaps.
  - No events were recorded after any task finished, and nothing was committed after the frozen ledger cursor.
  - There were no protected-setting or process violations.
  - The scores recompute from the snapshots.
- **Timing:** time is measured from Start to Confirm finish. Preparation and reading time are excluded, and the time spent waiting for the AI is included. Before the pilot, platform timing was validated against an independent clock to within about 10 ms (see handoff §8).

## 3. Key results

| Task | Condition | Time (s) | Score start → end | Committed changes | AI runs (pending s) | Chat turns |
|---|---|---|---|---|---|---|
| A1 Personal setup | baseline | 265.9 | not scored | 52 (46 net settings) | 0 | 0 |
| A2 Graphics, casual | baseline | 66.0 | 2 → **8/8** | 8 | 0 | 0 |
| A3 Exact settings | baseline | 28.3 | 0 → **4/4** | 4 | 0 | 0 |
| A4 Volume recovery | baseline | 21.2 | 0 → **1/1** (manual, 60→80) | 2 | 0 | 0 |
| B1 Personal setup + transfer | adaptive | 1255.5 | not scored | 87 (35 net settings) | 4 (16.8) | 4 |
| B2 Graphics, competitive | adaptive | 193.4 | 2 → **7/8** | 10 | 3 (12.8) | 3 |
| B3 Exact settings | adaptive | 55.8 | 0 → **4/4** | 4 | 1 (0.02) | 1 |
| B4 Volume recovery | adaptive | 14.9 | 0 → **1/1** (History undo, 40→80) | 2 | 0 | 0 |

- **Completion:** all 8 tasks completed with one attempt each. There were no retries, no tasks marked unavailable and no facilitator notes or interventions in-app.
- **Block totals:**
  - Block A: 381.4 s.
  - Block B: 1519.6 s, of which B1 was 1255.5 s.
  - Excluding the personal-setup tasks: A2–A4 took 115.5 s and B2–B4 took 264.1 s.
- **Accuracy:** goal score A2 8/8 vs B2 7/8. Exact-settings score A3 4/4 vs B3 4/4. Recovery 1/1 in both blocks.
- **AI:** 8 runs in the scored tasks, all succeeded with no fallbacks.
  - Model-backed latency: 2.6–11.0 s. The longest was the 15-item B1 "configure everything" plan, with 2 model calls.
  - Deterministic rules path: under 25 ms (the B1 keybind transfer check and B3 exact settings).

Per-task detail is in `data/task_summary.csv`, `data/setting_changes_by_task.csv` and `data/ai_runs.csv`.

## 4. Analysis by task

### Block A (baseline)
- **A1 (266 s):**
  - **Extent:** an extensive personal setup of 46 net setting changes across every category.
    - Competitive video: everything Low, FPS cap 300, V-Sync off, Reflex On+Boost, Fullscreen with Fill aspect, bloom/vignette/distortion off.
    - Stats overlays: Client FPS, Network RTT and Packet Loss turned on.
    - Rebinds: crouch to Left Shift, walk to Caps Lock, drop to C, abilities to mouse thumb buttons and G, team PTT to N.
    - Other: crosshair changes, colour-blind enemy highlight (yellow, deuteranopia), minimap fixed, aim sensitivity 0.35→0.55.
  - **Interpretation:** an experienced, competitive-oriented player profile.
- **A2 (66 s, 8/8):** the participant went straight to Video → Graphics Quality and raised all 8 rubric settings with no detours. There were no protected-setting violations.
- **A3 (28 s, 4/4) and A4 (21 s, 1/1):** both fast and correct. A4 was restored by hand to 80%.

### Block B (adaptive)
- **B1 (1255 s; the dominant cost of block B):**
  - **Discover (from 6 s into the task):** opened at 00:32:02, 6 s after Start, and used intensively for about 8 minutes, with 17 offers, 38 card views and 21 card actions.
    - Accepted 6 rules-based transfer cards: MSAA, shader detail, model/texture detail, push-to-talk N, walk Caps Lock, and master volume, edited 0.7→0.6.
    - Rejected one (centre dot).
  - **Chat:** "I just installed CS2; configure everything for competitive FPS and clarity" produced a 15-item AI plan (11.0 s).
    - P01 reviewed it item by item in Changes, then applied it.
    - Accepted unchanged: 5 (V-Sync off, AO off, POM off, HDR Performance, mute MVP music).
    - Accepted with edits: 2 (Reflex → Enabled+Boost; particle detail → Low rather than Medium).
    - **Effectively declined: 8**, all edited back to the current value (shadow quality, both EQ profiles, radar dynamic zoom, large player count, player colours, mute enemy team, predict body shots).
    - The AI's audio, radar and HUD suggestions were largely rejected, while its frame-pacing and graphics suggestions were largely accepted.
  - **Transfer:** "review my movement and utility binds and see if they match my VALORANT settings" took the deterministic cross-game path (21 ms). Duck = SHIFT, walk = CAPSLOCK and drop = C already matched, following earlier Discover and manual changes.
  - **Follow-up questions:** two (EQ explanation; whether changing these settings gives a competitive advantage), answered in about 3 s each.
  - **Manual changes:** grenade/utility binds, sensitivity 1.34, 4:3 resolution 1280×960, crosshair style and colour, console on, and max matchmaking ping 31.
  - **Transfer outcome:** the core movement and comms binds carried over from A1 with assistance. Sensitivity was set by hand, not converted.
  - **Caveat:** the length of B1 reflects free-form, exploratory personal setup with many review/edit steps. It is not a like-for-like efficiency comparison with A1.
- **B2 (193 s, 7/8):**
  - **AI plan:** P01 pasted the full task text into chat and got an 8-item plan (6.9 s).
  - **Disposition:** 6 accepted unchanged and 2 edited (Reflex → Enabled+Boost, particles → Low). The participant also changed texture filtering by hand.
  - **The missed point:** the AI proposed global shadow quality High → Medium, but P01 returned it to High. The sequence was: asked "where are the rest of the graphics settings, do they not affect frame rate", then "find me the shadow stuff" (guided to Video › Advanced Video › Presets), then reverted shadows. P01 deliberately kept shadow quality. In CS2, shadows carry competitive visibility information, which plausibly explains the rubric mismatch.
  - **Trust:** the answer about the remaining graphics settings was generic. That moment shows P01 checking the assistant's coverage rather than trusting it.
  - **Rules:** there were no protected-setting violations.
- **B3 (56 s, 4/4):** P01 pasted the exact task text. The rules fast path (16 ms) staged radar rotating, Show ping Always and Master Volume 40%, and gave HUD-edge guidance: "Open Video › HUD Edge Positions … set 0.85 … select Done". P01 applied the staged items and set the HUD edge by hand. Most of the time was spent on the HUD slider (17 HUD draft changes).
- **B4 (15 s, 1/1):** recovered via History: re-stage, then undo of the B3 volume change. This is the fastest task in the study, about 30% faster than manual A4.

### Cross-cutting observations
1. **How the assistant was used:**
   - P01 used it as a planner, then a reviewer.
   - P01 delegated broad goals ("configure everything", the B2 and B3 task texts).
   - P01 kept tight control through item-level edits: 11 edits in B1 and 2 in B2.
   - No suggestion was applied without review. There were no committed writes from chat.
2. **Accuracy:** essentially at ceiling in both conditions (A 13/13, B 12/13). With a single participant, there is no evidence of an accuracy benefit or cost from assistance.
3. **Time:**
   - Adaptive was slower for goal and exact tasks (B2 193 s vs A2 66 s; B3 56 s vs A3 28 s), with AI-pending time a minor share (B2 12.8 s, B3 0.02 s).
   - The cost came from reviewing, editing and verifying suggestions, plus manual HUD work.
   - Recovery with History was faster (15 s vs 21 s).
   - Confounds: the game (VALORANT vs CS2) and the fixed order are confounded with condition, and the tasks differ in menu depth.
4. **Discover:** very heavily used once found. The assistant's audio and social suggestions mismatched this player's preferences more than its performance suggestions did.
5. **Latency:** acceptable throughout (≤11 s). The deterministic paths were instant.

## 5. Caveats and deviations to report

- **n = 1 formative pilot.** There is no inferential statistics, no causal claims and no real-FPS claims. Condition is confounded with game and order.
- **The B1 ledger labelling** (see §2): 8 items were "applied" with no change.
- **Free Exploration activity outside the scored tasks** (stored separately; it cannot affect scores):
  - **23:28 UTC, about 40 min before A1:** Free Exploration in adaptive mode (Discover, History, Changes), logged as participant actor. Probably facilitator setup checks. **If P01 saw this, they were exposed to assistance before block A.**
  - **00:15:08 UTC, between A1 and A2:** three VALORANT graphics settings were set to Low in Free Exploration within 0.5 s, from a browser window that did nothing else. It did not affect A2, which started from the normal fixture at 2/8. The cause is unknown.
  - **00:24 UTC, pre-B demo:** an experimenter-labelled session opened the **Discover** tab and viewed its cards just before B1. The script says to point out Chat and Changes only. If P01 saw Discover then, the finding that they opened Discover 6 s into B1 is **not spontaneous**.
  - **00:59–01:18 UTC, after B4:** Free Exploration in adaptive mode with Experimenter on. The chat asked **B-Q1 and B-Q2 verbatim** (the MSAA and Shader Detail comprehension questions) and "take me to show network problems" (a post-B navigation-probe target). If P01 typed these, the **post-B comprehension answers for B-Q1/B-Q2 and the post-B navigation probe were assisted** and should be excluded or flagged. If the facilitator typed them, they are irrelevant.
- **Script deviations:** time caps were removed. The script's "Each task has a time limit" and "At the cap, let the app time out" lines no longer apply.

## 6. Files

| Path | Contents |
|---|---|
| `data/gameplan-P01.json` | **Complete export.** Manifest, protocol, attempts, dependencies, snapshots, scores, all events, full per-attempt and Free Exploration database dumps (settings, change ledger, proposals, chats, agent runs with prompts, telemetry and token counts), proposal ledger, validation |
| `data/gameplan-P01-attempts.csv`, `-events.csv`, `-scores.csv`, `-proposalLedger.csv` | The platform's CSV tables |
| `data/task_summary.csv` | One row per task: time, scores, AI runs, AI-pending time, chat turns, changes, navigation |
| `data/chat_transcript.md`, `data/chat_messages.csv` | Every chat turn with replies, staged suggestions, route and latency |
| `data/ai_runs.csv` | Every agent run: route, latency, model calls, tokens, prompt |
| `data/proposal_dispositions_corrected.csv` | Proposal ledger plus `analysisDisposition` (fixes the 8 no-op "applied" items) |
| `data/setting_changes_by_task.csv` | Net setting changes (initial vs final snapshot) per task |
| `data/event_type_counts.csv` | Event-type counts per workspace |
| `studies/` | Raw SQLite: study registry `study.db` plus `study_9115efc5eb45/` (the 8 per-attempt databases and `study-free.db`). Re-verify from the repo root with `python scripts/verify_study_export.py study_results/P01/data/gameplan-P01.json study_results/P01 --source .` (expected: only the B1 no-op ledger error) |

## 7. Still to add (from the paper worksheet)

To complete the analysis, transcribe these into `manual_measures.csv` (or a markdown table) next to this README:
- Background, plus familiarity with VALORANT and CS2 (1–7).
- Pre and post comprehension answers: A-Q1–4 and B-Q1–4, scored /8 per the worksheet key.
- Recognition selections for A and B. Hits and false alarms are each scored /4; the keys are in handoff §5.
- Navigation probes: target, found yes/no, seconds.
- NASA Raw TLX: 6 subscales × 2 blocks.
- C1–C6 for both blocks, and B1–B5 assistant ratings.
- Discover noticed/prompted, observed AI-only waiting, and interview answers and quotes.
- Who operated Free Exploration at 23:28, 00:24 and 00:59–01:18 UTC (see §5).
