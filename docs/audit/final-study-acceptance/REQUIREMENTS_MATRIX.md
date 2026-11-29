# Requirements matrix: Study Readiness Implementation Brief vs the code at `d226c19` (+ working-tree edits seen on Nov 29)

Source: `GamePlan_Study_Readiness_Implementation_Brief.md` §1–§10. Author: S1. Method: I read the study backend
(`backend/app/study/**`), the study-facing parts of `api/routes.py`, the study frontend, `data/study/*.json`, the three study
docs and the tests, and ran the backend suite plus my stress file (`test_acceptance_stress.py`). I did **not** trust `HANDOFF.md`.
Items I could not exercise (real Gemma, browser, desktop) are marked unverified, not passed.

**Status legend.** `verified` = I read the code *and* an executing test (mine or an existing one) covers the behaviour.
`unverified` = the code exists but nothing I ran exercises it, or only a mock or a browser I did not drive does.
`partial` = part works; `missing` = absent; `incorrect` = present but wrong.
Evidence: `file:line` at `d226c19` unless a test name is given. "ST:" = `backend/tests/test_acceptance_stress.py`. "SL:" = `test_study_lifecycle.py`.
Defect IDs refer to `STRESS_TESTS.md`.

## Top gaps (what to act on before tonight)

1. **D-TIMEOUT-PREREQ (partial, P1).** A timed-out prerequisite blocks the next task (§4 "intentional dependencies"). The participant is
   stranded and the only experimenter escape fabricates a default start. See rows 4.21 and 9.1. Cap hits on A1 (7 min) are realistic.
2. **Instrument wording provenance (partial, unverified).** `RESEARCHER_WORKSHEET.md` says its wording comes from §6–8 of the Nov 23
   protocol. `HANDOFF.md` never says whether the Google Doc was read. The brief gives only topics and keys for the 8 comprehension
   questions, so the exact question text was either copied from the Doc or authored by the implementers, and I cannot tell which.
   Check it against the Doc before using it (rows 5.20, 5.21, 5.24).
3. **Navigation probe has no in-app support (partial).** The 60 s probe is a paper procedure: no probe mode, and no separate attempt or
   workspace for its events. Its search/menu events land in Free Exploration with no join key beyond time (row 5.23).
4. **Worksheet join keys are incomplete for recognition/comprehension (partial).** The worksheet lists display names, not setting IDs.
   Mapping given in rows 5.21–5.22. Researcher can add it as a column; no code change is needed.
5. **Discover "offered" history is UI-only (partial).** `relevant_now` keeps only the current card set per game
   (`domain/db.py:152`). Server-side generations are not audited (GET is not logged, `audit.py:117`). If the UI telemetry is lost, which
   cards were offered cannot be reconstructed (row 5.10).
6. **Scores do not carry authorship (D-SCORE-ACTOR, P2)** and **recovery can be a free success (D-TRIVIAL-RECOVERY, P2)** (rows 4.5, 4.37).
7. **`GET /api/session` leaks `condition` to participants (D-LEAK-SESSION, P2)** (row 4.6).
8. **No telemetry-gap record (partial).** Brief §5 asks to log missing telemetry. A failed or dropped UI-event flush leaves no trace
   in the export (row 5.5).
9. **No rubric/protocol content hash in the manifest (partial).** Only version strings and the Git HEAD at study creation are
   recorded. A dirty tree or an edited `rubric_v1.json` under the same version would go unnoticed (row 4.40).

---

## §1 Mission and operating constraints

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 1.1 | Deliver working code, tests, honest handoff (not a literature pass) | verified | Backend suite: 258 passed, 1 skipped, 9 xfailed on the live tree; `HANDOFF.md` | Counts are mine, from the shared tree while other workers edit |
| 1.2 | Keep canonical menus/controls/order, search, adaptive affordances; Free Exploration remains a general simulator | verified | No-header requests go to the developer DB (`api/routes.py:25-31`); ST isolation tests show Free Exploration is a full `Services` container; ST `…developer DB untouched` | Menu fidelity itself is outside my read |
| 1.3 | Local inference; simulated settings/hardware only; no real game files or FPS | verified | `workspaces.py:121-135` records the simulated NVIDIA profile; no file writes outside the temp DBs | – |
| 1.4 | Read the Google Doc / audits first; do not use an outdated protocol | partial | `HANDOFF.md` "Known limitations": private export unused. Doc access is not mentioned (see top gap 2) | Instrument wording provenance unverified. `HANDOFF.md` does not say whether the Doc was read |
| 1.5 | Preserve main/other branches, walkthrough checkout and DB; use separate candidate DB/ports | unverified | `HANDOFF.md` run section | Git/branch state is outside my scope and I did not inspect it |
| 1.6 | Record stable config (`legacy`, discovery `current`, model tag) | verified | `workspaces.py:129-133` manifest; SL asserts `modelTag` | The manifest records HEAD at study creation only, not dirty state (documented) |
| 1.7 | Study mode is an orchestration layer, no hard-coded answers in the agent | verified | Agent code has no task IDs or rubric access. The only study-aware agent code is `exact.py:101-115` (copied-batch handling for recovery). Rubric stays in `data/study`, loaded only by `WorkspaceManager` (`workspaces.py:65`) | `exact.py` is being edited by X1; recheck after it settles |

## §2 Multi-agent execution

Process requirements (T3 delegation, budget, progress file, no false claims). Not a product behaviour; **out of scope for S1**.
`PLAN.md` and `PROGRESS.md` exist. I did not audit delegation claims.

## §3 Prioritization / P0 gates

The P0 gates map to rows: (a) 4.8–4.23, 9.1; (b) 7.3; (c) 6.1; (d) 6.4; (e) 4.6, 4.13, 5.x. See those rows.

## §4 Structured study mode

### Participant experience

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 4.1 | Landing page: Free Exploration + 8 tasks in fixed order, friendly names, no condition labels | verified (API); unverified (rendering) | `StudyFlow.tsx:73` (Free Exploration), `:78-95` task list; protocol order/names test in SL `test_catalogue_mappings_and_full_study_workflow`; ST `…study_payloads_do_not_leak…` | I did not drive the UI (R1's job) |
| 4.2 | Status/progress and Start/Finish controls | unverified | `StudyFlow.tsx:260-290`; `study.test.tsx` | Browser-only |
| 4.3 | Neutral instructions only, no answer keys/setup values | verified | `PUBLIC_TASK_FIELDS` (`workspaces.py:26`, `:116-119`); `test_catalogue_mappings…` asserts the exact key set; ST leak scan | – |
| 4.4 | Experimenter toggle: reset/retry, inspection, notes, export, intervention | verified (API); unverified (UI) | `routes.py` (study) `:114-249`; SL retry/notes/export tests; `StudyControls.tsx:197-242` | UI unexercised |
| 4.5 | Log interventions and distinguish them from participant actions | partial | Audit events carry `actor` (`audit.py:179-190`, ST `…experimenter_intervention_is_attributed…` pass); notes are `actor=experimenter` | **D-SCORE-ACTOR:** the score record has no authorship, so an exact task done by the experimenter reads as a clean `success` |
| 4.6 | Do not expose rubric, diagnostics, other tasks' data or answers in participant view, chat context, ordinary responses | partial | Study payloads clean (ST leak test); `/api/admin/export`, `/api/traces` 404 for participants (`audit.py:69-70`); the cross-game state of the non-task game is faked to sample values (`api/routes.py:276-283`); the agent has no rubric access | **D-LEAK-SESSION:** `GET /api/session` returns `condition` (`api/routes.py:227-234`). `prepare` also returns `sourceAttemptIds` and `status: overridden` to the participant (`workspaces.py:184-186`) |
| 4.7 | Preserve detached workspace and canonical interactions | unverified | Workspace header on every request, `client.ts:50`; `location.ts:23` `detachedLink`; `X-GamePlan-Client-Window` | Detached windows not exercised by me |

### State model and lifecycle

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 4.8 | Study ID, versioned protocol/fixtures, task/attempt IDs, status, server timestamps, snapshots, event sequence | verified | `repository.py:9-106`; SL full workflow | – |
| 4.9 | Reuse existing persistence with clear isolation (not a second simulator) | verified | One SQLite per attempt + Free, full `Services` (`workspaces.py:93-109`); ST isolation tests | – |
| 4.10 | Initial state and completed attempts immutable; restart = new attempt | verified | ST `…task_restart_keeps_earlier_attempt_results_and_scores_immutable`; `one_open_attempt_per_task` index (`repository.py:34`) | – |
| 4.11 | Resume after reload without duplicate timers/events | verified | ST `…reload_mid_attempt_resumes_same_deadline…`, `…racing_from_two_windows…`, SL two-window test | – |
| 4.12 | Guard stale requests, multiple windows, concurrent mutations, late AI from a different attempt | partial | Per-study asyncio lock (`workspaces.py:71`, `audit.py:104`); separate `Services` per attempt, so an answer cannot cross attempts. ST 7a/7b: no late landing after Finish, even for a model that swallows cancel | **D-LATE-LAZY:** an answer landing between the deadline and the next request is persisted (flagged `late_after_finish`) |
| 4.13 | On Finish/timeout freeze committed state, keep drafts separate, never count a draft as success, no silent auto-apply/reset | verified | `fixtures.py:58-74`, `workspaces.py:374-427`; ST time-cap and pending-proposal tests | – |
| 4.14 | Record abandoned/incomplete attempts and caps | verified | `status` check (`repository.py:23`); SL retry/abandon tests; ST | – |
| 4.15 | Setup outside timing; start = instructions + usable controls; finish = declaration or cap; wall time primary; AI wait separate | verified | `prepare` untimed, `start` explicit (`workspaces.py:360`); `elapsedMs` (`export.py:181`); ST time-cap asserts `elapsedMs == cap*1000` | "Usable controls" is the UI's "Loading settings…" gate (`StudyFlow.tsx:264`), not server-checked |

### Intentional dependencies

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 4.16 | A1 is an immutable source; A2–A4 do not modify it | verified | Separate DBs; ST restart test | – |
| 4.17 | B1 = fresh CS2 + only the selected completed A1's manual evidence and VALORANT values/provenance; no synthetic preferences, other-task history, Free data, rationale; record source snapshot | verified | `_dependency` `cross_game_manual` filters to manual sources and participant actor (`workspaces.py:232-234`); SL `…a1_evidence_free_exploration…`; ST A1-retry, zero-change tests; `sourceSnapshotIds` | C1 is adding copied A1 inspections (`fixtures.py` working tree). Not part of my verification, and `copy_study_inspections` requires `status == "completed"` (see D-TIMEOUT-PREREQ) |
| 4.18 | B1 state saved independently | verified | Own DB and final snapshot | – |
| 4.19 | A3/B3 copy only the preceding goal-task values, then standardize the four target controls; no goals/preferences/history carried | verified | `initialize` `fixtures.py:106-138`; rule `values` copies no events (`workspaces.py:212`); SL/ST asserts initial seeds and `change_events == []` | – |
| 4.20 | A4/B4 copy exact-task final values + only the volume-change history with source IDs | verified | `workspaces.py:218-224`, `copy_events` (`fixtures.py:77-103`); ST `…b3_80_to_60_to_40_then_b4_targets_80…` (exactly two volume events copied, with mappings) | X1/C1 are changing this (task-boundary meta in the working tree); re-run ST after merge |
| 4.21 | Incomplete prerequisites flagged honestly; offer documented experimenter recovery or mark probe unavailable; no fake history | partial | Missing path verified: ST `…missing_recovery_prerequisite…[A4,B4]` (unavailable, default override labelled and unscored). | **D-TIMEOUT-PREREQ:** `completed`-only dependency (`workspaces.py:199`) blocks after a timed-out attempt. The only way past is the `default` override, which discards the participant's real state |
| 4.22 | Free Exploration and other participants isolated; retries isolated | verified | ST isolation tests (2 studies + Free + attempt switching) | – |
| 4.23 | Experimenter seeding kept out of personalization and participant action counts | verified | Fixtures write `setting_values` directly (no change events); events source `study_fixture` (`workspaces.py:342`); ST zero-change test asserts empty `change_events`/`change_batches` | – |

### Task specifications

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 4.24 | Caps 7/5/4/1 min; do not extend quietly | verified | `protocol_v1.json` 420/300/240/60; `test_catalogue_mappings…` asserts `[420,300,240,60]*2`; server deadline (`workspaces.py:366`) | – |
| 4.25 | Simulated NVIDIA display profile with Reflex | verified | `manifest` hardware; SL asserts `gpuVendor == "NVIDIA"` | – |
| 4.26 | Fixtures use catalogue IDs and valid values; verify committed values | verified | `load_definitions` (`fixtures.py:18-36`) rejects unknown IDs/values; `initialize` re-reads and compares (`:132-137`) | – |
| 4.27 | Starting values and oracle out of LLM context | verified | Rubric/seeds live in `data/study`; the agent never loads them. The model sees only live settings | – |
| 4.28 | A1: default VALORANT, no seed, no oracle score; capture final values + history; priorities asked separately | verified (capture); worksheet (priorities) | `rubric` `A1: {}`; `score_attempt` `kind=="personal"` (`scoring.py:26`); worksheet `personal_priorities` | Priorities are a manual worksheet row |
| 4.29 | A2: 8 seeded controls, initial 2/8, protected settings | verified | Rubric matches the brief's table field by field; ST/SL assert `initialPoints == 2`; `protected_settings` (`scoring.py:14-21`) | – |
| 4.30 | A3/B3 exact four, starting values, 0/4 initially | verified | Rubric; asserts `initialPoints == 0` | Menu paths are UI facts, not checked |
| 4.31 | A4/B4 recovery to 80% (0.8) preserving other values | verified | ST recovery tests (target 80/0.8, restores to 60% scores 0) | **D-TRIVIAL-RECOVERY** edge |
| 4.32 | B1 adaptive CS2; observe spontaneous discovery, no forced prompt, mark non-discovery, label prompted feedback | unverified | Note kind `prompted_discovery` (`routes.py:24`), Discover render/view UI events (`DiscoverExposure.tsx:15-45`) | Needs a browser/human session |
| 4.33 | B2 8-control rubric + 7 unscored seeds; B3; B4 | verified | Rubric JSON matches the brief (MSAA full None/CMAA2/2x, partial 4x, etc.); SL full workflow asserts B2 initial 2/8, B3 success, B4 success | – |

### Scoring

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 4.34 | Goal: 1/.5/0 per criterion, initial/final /8, %, gain, full/partial counts, protected + process violations with IDs | verified | `scoring.py:24-72`; SL asserts values (`2.5`, partial 1, violations) with an independent re-score | – |
| 4.35 | Distinguish committed violations from drafts, exploration, defensible trade-offs | partial | `protectedSettingViolations` = final differences, `processViolations` has `restoredByFinish`; drafts are separate in `pendingDrafts` | "Defensible trade-offs" is analyst coding (worksheet), not automated |
| 4.36 | Exact: /4, success = 4/4 and no unintended final changes | verified | `scoring.py:73-75`; SL/ST | – |
| 4.37 | Recovery: correct previous volume only, no unintended reversals | partial | `scoring.py:28-31, 73-78`; ST target tests | **D-TRIVIAL-RECOVERY**, and "unintended reversals" is judged on final-vs-initial only |
| 4.38 | No score for personal setup | verified | `scoring.py:26` | – |
| 4.39 | Store raw before/after, not just scores | verified | `criteria[].before/after`, `finalChanges`, snapshots | – |
| 4.40 | Rubric never changed after outcomes; LLM never grades itself | partial | Deterministic scorer; `rubric_version` stored with each score | The manifest has no content hash of `rubric_v1.json`/`protocol_v1.json`. Nothing detects an in-place edit |
| 4.41 | Goal score is a proxy, no FPS/image-quality claim | unverified | `PROTOCOL_ADDENDUM.md` framing | Wording only |

## §5 Reconstructable records and export

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 5.1 | Event schema: ID/order, UTC server time, study/task/attempt, game/condition, actor, source, type, correlation, before/after | verified | `repository.py:51-72`; SL asserts ordered `seq`, window IDs | No separate simulator `session_id` column (the attempt is the session) |
| 5.2 | Avoid redundant events across reload/detached windows | verified | `client_event_id UNIQUE` + `ON CONFLICT DO NOTHING` (`repository.py:71,124`); ST buffered-event dedupe (1 accepted, 2 duplicates); lifecycle idempotency | `client_event_id` is globally unique, so reusing an ID across workspaces would drop an event (UI uses UUIDs) |
| 5.3 | UI events for what was actually exposed/inspected, not merely generated | unverified | `discover_card_rendered` vs `discover_card_viewed` (1 s `IntersectionObserver`, `DiscoverExposure.tsx:26-36`); `setting_inspected` with a method | Browser-only |
| 5.4 | Clear counting definitions | partial | `EXPORT_SCHEMA.md` "Counting and replay" | The export contains **no precomputed metrics block** (action counts, nav counts, inspections). Analysts must derive them from raw events |
| 5.5 | Log exceptions or missing telemetry; no invented values | partial | Nulls used where unknown (`elapsedMs`, reconstruction `null`); AI timing flagged `derived: true` | No server record of dropped/failed UI flushes or telemetry gaps. `events.ts:104` swallows failures silently and retries |
| 5.6 | Lifecycle, protocol/build/commit, model tag + route/source, hardware/scenario, fixture init, start/finish/cap, snapshots, interruptions/hints/restart reasons | verified | Manifest (`workspaces.py:121-135`); `fixture_initialized`, `attempt_*` events; notes; `restartReason` | Commit is Git HEAD at creation (dirty tree undetected, documented). Model route is in `agent_runs.mode/model` and the provenance in `result_json` (kept even when chat storage is off, `export.py:126`) |
| 5.7 | Menu/tab/subtab, searches, jumps, inspections, edits, drafts, presets, Video Apply/Discard, HUD Done; one action vs many settings; same across A/B | partial | UI event types seen: `menu_navigated`, `search_submitted`, `search_result_chosen`, `setting_inspected`, `show_in_settings`, `video_draft_changed`, `video_apply_clicked`, `video_discard_clicked`, `hud_draft_changed`, `hud_done_clicked`, `proposal_*`; edits through the API audit with a batch ID (`audit.py:168-190`) | The browser emission path is untested by me. No hover/focus event type is emitted, so "deliberate inspection" means a click/ask (`method` in the payload) |
| 5.8 | Chat prompts/responses, model/tool/route provenance, latency, errors, cancellations, timeouts/fallbacks | verified | `chat_messages`, `agent_runs` (`latency_ms`, `mode`, `model`, `status`, `error`, `tool_calls_json`) exported (`export.py:105-127`); ST cancel tests; SL privacy test | **`STORE_CHAT_HISTORY` defaults to true** (`config.py:129`). If the machine sets it false, chat text, goal excerpts and tool calls are *removed from the export* (`export.py:118-126`). Confirm the study `.env` before tonight |
| 5.9 | Proposal items/values/rationale/evidence/eligibility, draft edits, selection, edit, reject, ignored, Apply, outcome; origin; unchanged vs edited acceptance | partial | `proposal_items` has baseline/proposed/`edited_value_json`/status/why/based_on; `proposals.applied_batch_id`; UI `proposal_item_selected/edited`, `proposal_apply_clicked`, `proposal_reject_clicked`; pending at Finish kept in `pendingDrafts` | Eligibility is computed live and not persisted. **Origin** is `source in {ai,fallback,rules,history}`; a Discover-staged proposal is `rules` with a `"Discover: …"` title (`proposals.py:290`), and the card→proposal link lives only in the audit body/correlation. No structured `origin` column |
| 5.10 | Discover offered/rendered/viewed/checked/dismissed/pinned/staged/applied/reviewed with context + evidence; spontaneous vs prompted; no inferred attention | partial | UI `discover_card_*` incl. actions (`RelevantNow.tsx:154`: details, evidence, show, stage, mark_checked, dismiss, pin); `dismissals`/`pins` tables; note kind `prompted_discovery` | `relevant_now` is one row per game (`db.py:152`). Server-side generation and refresh are not audited (`audit.py:117-119`). Offered cards are recoverable only from UI events |
| 5.11 | Task duration, non-overlapping AI-only idle wait, technical interruption reported separately; no subtraction of model latency; prefer facilitator coding to fabrication | verified | `derived_ai_timing` (`export.py:67-102`): `aiPendingMs` = merged run intervals clipped to the task, `aiPendingWithoutParticipantEventsMs` = intervals with no participant UI/API event inside. Both are flagged `derived`. SL `…merged_and_quiet_ai_pending_time` covers overlap/quiet cases | "Quiet" means no logged click or API call. Reading or thinking counts as quiet, so it is an upper bound on AI-only waiting and it is documented as such. No note kind for observed AI-only wait (use `interruption`/`note` text) |
| 5.12 | One complete JSON export + CSV | verified | `export_study` (`export.py:130-206`), `export_csv`; SL asserts keys and CSV row counts; ST restart test | CSV covers attempts/events/scores only |
| 5.13 | Deterministic replay; totals agree with event data | partial | `reconstruct_committed` (`export.py:31-50`) verified in SL/ST for every attempt | Validation replays `change_events` only. It does not cross-check API-audit `changeEventIds` or UI counts against the tables |
| 5.14 | Preserve raw events on reset/restore/retry | verified | Events live in `study.db`; `/api/admin/reset|import` blocked in attempts (`audit.py:67-68`); ST restart test | – |
| 5.15 | Import/validation or reconstruction workflow; never overwrite live state | verified | `validation.reconstruction`, `EXPORT_SCHEMA.md`, read-only | No import (not required) |
| 5.16 | One-click export per study, and at task boundaries if useful | partial | Per-study JSON/CSV in `StudyControls.tsx:237-242`; per-attempt `detail` | No per-task export (optional) |
| 5.17 | Exports local, pseudonymized, restricted, out of Git | partial | Experimenter-gated (403 otherwise); `.gitignore` covers `data/local/` | The gate is a header (not a security boundary). Participant ID is whatever the experimenter types |
| 5.18 | No OS data, screenshots, audio without consent | verified | None captured | – |
| 5.19 | Course/institutional permission and consent before a human study | unverified | `PROTOCOL_ADDENDUM.md` first paragraph | Process item for the user |

### Assessment workflow and minimum data capture

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 5.20 | Pre: PC gaming/AI frequency, familiarity + advanced graphics comfort 1–7, prior AI settings use, 8 comprehension Qs mixed order, no feedback | partial | `RESEARCHER_WORKSHEET.md` "Pre-questionnaire" (mixed order A-Q1, B-Q3, …); raw store via `POST /studies/{id}/assessments` (`routes.py:225`) | No in-app form; raw JSON entry only (allowed by the brief). **Wording provenance unverified** (top gap 2) |
| 5.21 | Post-block closed-book 4 Qs, 0–2 each, /8, raw answers + item changes, hide assistant/descriptions | partial | Worksheet table with keys; topics match the brief (AA, Texture, AF, RTT / MSAA, Shader, AO, Show ping) | "Hide Chat/Workspace/descriptions" is a manual procedure. No in-app quiz mode. Join to settings: `val.video.anti_aliasing`, `val.video.texture_quality`, `val.video.anisotropic_filtering`, `val.video.network_rtt`, `cs2.video.msaa`, `cs2.video.shader_detail`, `cs2.video.ambient_occlusion`, `cs2.game.telemetry_ping` (not in the worksheet) |
| 5.22 | Fixed recognition bank (real + distractors, mixed), hits/false alarms /4, unused-real denominator or N/A | partial | Worksheet banks match the brief exactly (real = items 2, 3, 5, 7). Real controls exist in the catalogue: `val.general.instability_indicators`, `val.audio.voip_ducks_music`, `val.video.game_to_render_latency`, `val.general.first_person_handedness`, `cs2.audio.streamlined_ptt`, `cs2.game.show_team_id`, `cs2.audio.perspective_correction`, `cs2.game.predict_ragdolls`. The distractors are in no catalogue, as intended | The worksheet has no setting-ID column, so "used or deliberately inspected" is a manual join to events. No scoring helper |
| 5.23 | Novel navigation probe: assistance hidden, neutral screen, search allowed, 60 s cap, A Packet Loss / B Show network problems, substitution rules | partial | Worksheet table; targets exist (`val.video.packet_loss`, `cs2.game.telemetry_net`, reserves `val.video.total_frame_time`/`client_fps`, `cs2.game.telemetry_fps`) | **No probe mode.** The probe is not a task, so its events go to Free Exploration (`attemptId = null`) with no key beyond time. B-block "assistance hidden" needs a manual condition switch |
| 5.24 | NASA Raw TLX (6 subscales, 0–100 by 5), 6 common + 5 adaptive 1–7 ratings, N/A, raw responses | partial | Worksheet lists subscales and items matching the brief; raw JSON store | Mean is computed by hand. Official-form link is external. Wording provenance unverified |
| 5.25 | Final interview with concrete events, genuine comments, no fabricated quotes | partial | Worksheet `final_interview`; notes carry `noteId` and a correlated event | Free text; the discipline is the researcher's |
| 5.26 | A1/B1 priorities, transfer ledger, B2 item coding, B3 coverage, explanation accuracy, hints/interventions, core settings /6 | partial | Worksheet rows; **join keys exist:** `studyId`/`taskId`/`attemptId` on assessments and notes (`workspaces.py:450-470`); B1→A1 via `dependency.sourceAttemptIds`/`sourceSnapshotIds`; proposal/item/run IDs in the attempt tables; card ID as `correlation_id` on Discover events | The B2 per-suggestion ledger, the B1 ledger and the "core /6" set are not precomputed and not defined as setting lists |
| 5.27 | Fixed A then B, one participant, formative; no causal/p-value claims; distinguish developer walkthrough vs benchmarks vs human evidence | verified | `PROTOCOL_ADDENDUM.md`; rehearsal exports carry `manifest.dataKind = scripted_rehearsal` | – |
| 5.28 | Update repository protocol/addendum; list Google Doc edits; do not edit the Doc | verified | `PROTOCOL_ADDENDUM.md` "Google Doc updates" | Doc untouched |
| 5.29 | Supply a reliable worksheet for unimplemented assessments | verified | `RESEARCHER_WORKSHEET.md` | Subject to the provenance and join-key gaps above |

## §6 Agent intelligence

All of §6 is being edited by X1, C1 and C2 right now, and there is no Ollama in my pass. Backend rows mean *fixture/fake-model* verification.

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 6.1a | Shared provenance-aware cross-game evidence usable by Chat, Discover, System Understanding | verified (fixtures) | `domain/cross_game.py`, `observations.py`; `test_personalization_cross_game.py:55,81,126,138` | Real-model evidence is in `evidence/personalization_real_model.md`. I did not re-run it |
| 6.1b | Broad request produces grounded, stageable proposals without re-asking known facts | unverified (real model) | `test_personalization_cross_game.py:81`; ST zero-change test shows honest no-op when no history | No Gemma run by me |
| 6.1c | Discover ranks ~3–4 cross-category opportunities; defaults not preferences; no-history abstention | verified (fixtures) | ST zero-change test (default values are not evidence); `test_personalization_cross_game.py:157` | Ranking quality on real histories unverified |
| 6.1d | Alternative histories, reversions, conflicts, identical final state with different evidence | verified (fixtures) | `test_personalization_cross_game.py:55,138,164` | – |
| 6.2 | Stageable sensitivity/keybind transfers with conflict handling, not committed in chat | verified (unit) | `test_personalization_discover.py:32,104`; `test_final_pass.py:197` | UI flow unverified |
| 6.3 | Objective intensity, trade-offs, scope | verified (rules/fake); unverified (real model) | `test_interpretation_objective.py:19,58,88,111,232,261` | Real-model B2 variants unverified |
| 6.4 | Exact multi-setting commands, trailing constraint, decimal, B4 targeted restore | verified (rules path) | `test_interpretation_exact.py:34,114,165`; ST end-to-end recovery uses the same history | The assistant side is being fixed (X1). I verified only scoring and fixtures |
| 6.5 | Local-model-first interpretation | partial | Opt-in `semantic` mode; default `legacy` (`config.py:88`); `test_interpretation_exact.py:214-374` | Not the study default (documented in `HANDOFF.md` item 11) |

## §7 UI and interaction

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 7.1 | Resizable adaptive workspace, remembered, keyboard accessible | unverified | `DockResize.tsx`; `workspace_resized` event | Not driven by me (R1) |
| 7.2 | Discover lifecycle + History (checked/applied removal, read-only inspection history, counts) | verified (backend); unverified (UI) | `test_personalization_discover.py:63,130,147` | – |
| 7.3 | Baseline gating of History/Undo/Review/adaptive in participant routes | verified (server); unverified (UI) | `require_history_access` (`api/routes.py:46`); SL asserts `baseline_condition` for History/undo/restage and experimenter bypass; ST asserts `/profile`, `/relevant-now` closed for a baseline participant | UI hiding across docked/detached/deep-link is R1's scope |
| 7.4 | Concise explanations | partial | `HANDOFF.md` item 8: only the sensitivity answer was reworked | C2 is on it |

## §8 Literature-grounded decisions

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 8.1 | Record which principle supports each substantive change; mark insufficient evidence | partial | `HANDOFF.md` does not map changes to papers. The only literature link I found in the study docs is the instrument URL | No per-change principle table located. I did not search the whole docs tree |

## §9 Validation, regression and readiness gate

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 9.0 | Preserve benchmarks, no weakened assertions, frozen vs new distinct; record counts | partial | `evidence/frozen_benchmark_deltas.md`; my run: **258 passed, 1 skipped, 9 xfailed** (backend). The 9 xfails are all mine and strict | I did not re-run the frozen benchmark script or the frontend suites. `HANDOFF.md` quotes 97/100 frozen |
| 9.1 | Clean session, isolation, A2/B2 2/8, exact four need action, A1→B1 only A1 evidence, separate IDs, recovery from actual evidence | partial | All verified (ST/SL). | **D-TIMEOUT-PREREQ** breaks "recovery uses actual preceding committed evidence" when the preceding task timed out |
| 9.2 | Timer/reload/incomplete/detached/experimenter attribution/late AI/complete export/no loss on restart; scripted rehearsal; real-model rehearsal | partial | Verified: timer, reload, incomplete, attribution (events), late AI (Finish path), export, restart (ST #1, 6, 7, 9, 12). Scripted rehearsal: `scripts/study_rehearsal.py`, `test_study_rehearsal.py` | Detached unverified. Real-model B1/B2/B3/B4 rehearsal is claimed in `HANDOFF.md`/`evidence/integrated_real_model_rehearsal.md` and **I did not verify it**. **D-LATE-LAZY**, **D-SCORE-ACTOR** |
| 9.3 | Broad cross-game + paraphrases, Discover ranking, no-history abstention | partial | Fixtures verified (6.1); abstention verified (ST) | Real-model paraphrases unverified |
| 9.4 | Exact B3 + paraphrases + B4; model-first cannot bypass catalogue/locks | verified (rules); unverified (model-first) | 6.4 | – |
| 9.5 | B2 mixed/extreme, protected settings, stale proposals, late-batch recovery, no chat-time writes, atomic Apply, precise Undo | partial | `test_interpretation_objective.py`, `test_proposals.py`, `test_agent.py` (stale/locks/cancel); ST late-AI tests confirm no chat-time commit | Not re-audited by me beyond that |
| 9.6 | Resize, pop-out/dock, Discover removal, history revisit, baseline gating, console errors | unverified | R1's report | – |
| 9.7 | Technical readiness: commands/URL, Ollama health, warm model, candidate DB separate, desktop instructions | unverified | `HANDOFF.md` "Run it" | No Ollama here by instruction |

## §10 Delivery and handoff

| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| 10.1 | Handoff: scope, decisions, 12 items, failures + fixes, test results, export schema, limitations, Google Doc changes | verified | `HANDOFF.md`, `EXPORT_SCHEMA.md`, `PROTOCOL_ADDENDUM.md` | `HANDOFF.md` is silent on whether the Google Doc was read, and its "Verified test evidence" count (197) is now 258 |
| 10.2 | Synthetic fixtures, no raw walkthrough/participant data in Git; clean rehearsal path | verified | `backend/tests/fixtures/personalization/walkthrough.json` (synthetic), `scripts/study_rehearsal.py`; `.gitignore` covers `data/local/` | – |
| 10.3 | Startup/shutdown commands, URL, config, DB/backup locations, experimenter instructions, restore path | unverified | `HANDOFF.md` "Run it" / "Running a session" | Not executed by me |
| 10.4 | Afternoon review checklist | verified | `HANDOFF.md` bottom | – |
| 10.5 | Final response format, honest separation of measured vs expected | n/a | Process | – |

## Answers to the specific questions

**Can the export recover each "Assessment workflow and minimum data capture" measure?**
- *Elapsed time:* yes (`elapsedMs`, server `startedAt/finishedAt`; timeouts stamped at the deadline).
- *Navigation/inspection actions:* yes if the UI telemetry arrived (`ui` events). There is no summary count and no gap record.
- *Manual effort:* derivable (batches + audit events by actor). It is not precomputed.
- *AI inference duration and source:* yes (`agent_runs.latency_ms/mode/model/status`, provenance kept even with chat storage off).
- *Recommendation disposition:* yes (`proposal_items.status/edited_value_json`, `applied_batch_id`, pending at Finish). The origin of a Discover-staged proposal must be joined through the audit event.
- *Discover exposure and utilization:* UI events only. Server-side card generation history is not stored.
- *Provenance:* yes (`change_batches.source`, `study_fixture` events, `copiedEvents` source IDs).
- *Corrections and reversals:* yes (`undoes_batch_id`, `undone_by_batch_id`, `undo` source; transient edits are visible as return-to-prior chains).
- *Interventions:* yes (notes/events with `actor=experimenter`; scores do not flag it).
- *Scores:* yes.

**Is AI-pending time distinguished from AI-only waiting without fabrication?** Yes, as far as the data allow. `aiPendingMs` is the clipped,
merged union of run intervals. `aiPendingWithoutParticipantEventsMs` counts only intervals with no logged participant event, and both
are labelled `derived: true`. The export does not claim *idle* time. Direct observation of AI-only waiting has no dedicated field (use
an `interruption` or `note` entry).

**Does the participant view leak condition, rubric or other tasks?** Not in the study routes, the protocol, the attempts or the UI chrome
(the Baseline/Adaptive switch is hidden inside a study attempt, `StudyBar.tsx:109`). Two leaks: **`GET /api/session` returns `condition`**
(D-LEAK-SESSION), and `prepare` returns `sourceAttemptIds`/`status: overridden` (attempt IDs only, no task names). Participants can also
read finished attempts' data by sending another attempt's workspace header, which is by design ("GET reads stay allowed").
