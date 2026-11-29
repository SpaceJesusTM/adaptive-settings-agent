# Study-readiness pass: architecture contract and workstreams

Branch `feat/study-readiness-walkthrough`, based on `4f6791b` (`audit/overnight-agent-intelligence`).
Source of truth: `GamePlan_Study_Readiness_Implementation_Brief.md` (Nov 29, kept one folder up, outside Git).
We did not use the private walkthrough export. Section 6.1 of the brief lists its manual edits, and we rebuild them only as synthetic fixtures.

## Ground rules for every worker

- Shared checkout: `adaptive-settings-agent/`. **Do not run git commands that change state** (no commit, stash, checkout, reset, rebase or clean). The coordinator does all commits. Read-only `git diff`/`git status` is fine.
- Edit only the files your workstream owns (see below). For a *shared* file, make small targeted patches and re-read it first, because another worker may have patched it in the meantime. Never rewrite a shared file wholesale.
- Do not touch `../adaptive-settings-agent-walkthrough`, `../adaptive-settings-agent-overnight` or `../adaptive-settings-agent-audit`. Do not touch `data/local/app.db` or `data/local/candidate/`. Tests use temp DBs (`tmp_path`).
- Do not read `~/Downloads` or `~/Documents`, and do not run anything that can raise a macOS permission prompt.
- Ollama (`gemma4:12b-it-q4_K_M` at 127.0.0.1:11434) is shared and slow. Default to deterministic tests with fake model factories. If you make real model calls, take the lock first, hold it for no more than 10 turns, and release it afterwards. Take it with `mkdir /private/tmp/gameplan-ollama.lock` and retry every 30 s while it fails. Release it with `rmdir /private/tmp/gameplan-ollama.lock`. Never run model benchmarks.
- If you start a server, use your own port (W1 20901, W2a 20902, W2b 20903, W3 20904/16904) and stop it before you finish.
- Do not weaken or delete existing assertions. If approved behaviour changes (baseline History gating, study orchestration, staging personal controls), update the test explicitly and give the reason in a comment.
- Test commands: `.venv/bin/python -m pytest backend/tests -q` (from the repo root, or set `--rootdir`) and `cd frontend && npm test -- --run && npm run build`. Look at `package.json` for the e2e command.
- When you finish, report: files changed, what you implemented and what is partial, the exact test commands and pass/fail counts, and open risks. Keep it under 60 lines.

## Architecture decisions (D#) – binding for all workstreams

**D1 Workspace isolation by database file.** Each study attempt, and each study's Free Exploration, gets its own SQLite DB file with the *existing* schema and a full `Services` container (store, profile, proposals, relevant_now, runner, crosshair), built by `build_services(...)` from a per-workspace `Settings` copy (`dataclasses.replace(settings, db_path=...)`). That gives complete isolation of chat, proposals, preferences, Discover cache, history and agent runs without adding an attempt column to every table. The catalogue registry is loaded once and shared.
Location: `<dirname(CSC2524_DB_PATH)>/studies/<studyId>/{study-free.db, <attemptId>.db}`. The study registry and event log live in `<dirname(CSC2524_DB_PATH)>/studies/study.db`, which has a new schema owned by W1.

**D2 Request routing.** The request header `X-GamePlan-Workspace: <attemptId | free:<studyId>>` selects the workspace. With no header, the request goes to the default developer DB (`settings.db_path`), exactly as today, so existing tests and Free-mode developer use stay unchanged. `svc(request)` in `api/routes.py` resolves the header through `app.state.workspaces` (a `WorkspaceManager`).
Any request that **mutates** a study attempt workspace gets **409 `attempt_not_active`** unless the attempt status is `in_progress`. Mutations include PUT/POST/PATCH/DELETE on settings, batch, proposals, chat, history undo/restage, pins/locks, profile and relevant-now actions. GET reads stay allowed for inspection.
The header `X-GamePlan-Actor: participant|experimenter` (default participant) attributes actions. Experimenter-only endpoints require `experimenter`. This is not a security boundary.

**D3 Late AI responses.** Finishing or timing out an attempt cancels its in-flight agent runs through the runner's existing cancel path and logs a `ai_run_cancelled_at_task_end` event. Proposals persisted after `finished_at` are excluded from scoring and flagged `late_after_finish` in the export. The final snapshot is captured in `study.db` at finish time and is authoritative even if the attempt DB is written later.

**D4 Fixtures and dependencies (versioned).** `data/study/protocol_v1.json` defines participant-safe task definitions: id, order, friendly name, neutral instruction text, game, condition, cap seconds, base scenario, dependency rule and kind. `data/study/rubric_v1.json` holds researcher-only seed values and scoring criteria by catalogue setting ID. The rubric is never served to participant routes and never enters the attempt DB or the LLM context.
Initialization happens outside timed work. It creates the attempt DB, resets it to the base scenario, copies dependency evidence, applies fixture seed values as `system`/`study_fixture` writes (not manual history), and then **verifies the committed values**.
- **A1:** fresh/default VALORANT, condition baseline.
- **A2:** A1 final committed values, plus the 8 seeded graphics controls.
- **A3:** A2 final committed values, plus the 4 target controls standardized to their initial values.
- **A4:** A3 final committed values, plus only the A3 Overall-Volume change events, copied with source attempt and event IDs.
- **B1:** fresh CS2 (adaptive), plus the VALORANT committed values *and manual change history* from the selected completed A1 attempt, with `source_attempt_id` provenance recorded. No chat, preferences, Free Exploration or other-task data.
- **B2:** B1 final CS2 values, plus the 8 seeded controls and the additional unscored values. No VALORANT history.
- **B3:** B2 final values, plus the 4 target controls standardized.
- **B4:** B3 final values, plus only the B3 Master-Volume change events (manual or AI-applied).

A missing or incomplete prerequisite gives `dependency_missing`, and an experimenter override uses documented default values, labelled as such. We never fabricate participant history.

**D5 Lifecycle.** The attempt states are `prepared → in_progress → completed | timed_out | abandoned`. Each restart is a new attempt with a reason, and old attempts stay immutable.
The server owns every timestamp. `started_at` is set at Start. `deadline_at` is `started_at + cap`. A request after the deadline finalizes the attempt lazily as `timed_out` at `deadline_at`, and the frontend also calls finish when its countdown expires.
Finish captures the final committed snapshot and records pending drafts separately; a draft never counts as success. Start and Finish are idempotent: a repeated call returns the same attempt state and logs no duplicate event, so reloads and multiple windows are safe.

**D6 Events.** `study.db.study_events` has these columns: `seq` (autoincrement order), `event_id`, `ts_utc` (server), `study_id`, `task_id`, `attempt_id`, `workspace_id`, `client_window_id`, `game`, `condition`, `actor` (participant/experimenter/system/agent), `source`, `type`, `correlation_id`, `setting_id`, `before_json`, `after_json`, `payload_json`, `client_ts` and `client_event_id`. `client_event_id` is UNIQUE, which deduplicates reloads and detached windows.
Events come from three sources:
- the server lifecycle and fixture code;
- an API audit middleware that records each mutating request in a study workspace, with route, sanitized body, status and response summary;
- UI events the frontend posts to `POST /api/study/events`: navigation (menu/tab/subtab), search, deliberate inspection, Discover rendered/viewed, review-tray views, HUD Done, Video Apply/Discard and Show-in-settings.

The export joins these events with the attempt DB tables (change_batches/events, proposals and items, chat, agent_runs, relevant_now, dismissals) for detail.

**D7 Baseline gating.** In a baseline participant view, History, Undo, Review/restage and every adaptive surface are hidden in all routes: docked, detached, deep link and condition switch. On the server, history undo/restage in a baseline workspace returns 409 `baseline_condition` unless the actor is the experimenter. `GET /history` stays readable for the experimenter, and logging continues.

## Study API contract (W1 implements, W3 consumes)

Every route is under `/api/study`. Participant-safe payloads never include a rubric, seeds, scores, conditions or other tasks' data.

| Method & path | Body | Returns |
|---|---|---|
| GET `/protocol` | – | `{version, tasks:[{taskId, order, name, instruction, game, capSeconds, kind}]}` (no condition, seeds or rubric) |
| POST `/studies` (exp) | `{participantId:"P01", notes?}` | `Study` |
| GET `/studies` (exp) | – | `[StudySummary]` |
| GET `/studies/{studyId}` | – | `Study` = `{studyId, participantId, protocolVersion, createdAt, freeWorkspaceId, tasks:[{taskId, order, name, status, attempts:[AttemptSummary], currentAttemptId}]}`, with participant-safe task status in `not_started/prepared/in_progress/completed/timed_out/abandoned` |
| POST `/studies/{studyId}/tasks/{taskId}/attempts` | `{reason?, sourceAttemptOverride?}` | `Attempt` (status `prepared`, `workspaceId`, `dependency:{status, sourceAttemptIds}`); this is the untimed setup |
| POST `/attempts/{attemptId}/start` | `{clientWindowId}` | `Attempt` with `startedAt`, `deadlineAt`, `serverNow` |
| POST `/attempts/{attemptId}/finish` | `{reason:"declared"/"cap"/"abandoned"/"experimenter_stop", clientWindowId}` | `Attempt` (final) |
| GET `/attempts/{attemptId}` | – | `Attempt` = `{attemptId, studyId, taskId, workspaceId, game, status, startedAt, deadlineAt, finishedAt, serverNow, finishReason}`, adding `condition` only when actor=experimenter |
| GET `/attempts/{attemptId}/detail` (exp) | – | initial/final snapshots, score, events count, dependency |
| POST `/events` | `{events:[{clientEventId, type, workspaceId, clientTs, payload, settingId?, correlationId?}]}` | `{accepted, duplicates}` |
| POST `/studies/{studyId}/notes` (exp) | `{taskId?, attemptId?, kind:"note"/"hint"/"intervention"/"interruption"/"prompted_discovery", text}` | note |
| POST `/studies/{studyId}/assessments` | `{instrument, taskId?, attemptId?, responses:{...}}` | stored raw |
| GET `/studies/{studyId}/export` (exp) | – | one complete JSON (manifest, protocol, rubric version, build/commit, model config, events, attempts, dependencies, snapshots, scores, attempt-DB tables, assessments, notes) |
| GET `/studies/{studyId}/export.csv?table=attempts/events/scores` (exp) | – | CSV |

The free workspace id is `free:<studyId>`. The frontend sends `X-GamePlan-Workspace` on **every** `/api` request while it is inside a study workspace, including from detached windows.

## Workstreams and file ownership

| WS | Owner | Scope | Owns (exclusive) | Shared (small patches) |
|---|---|---|---|---|
| W1 study backend | Codex | §4, §5, D1–D7 server side, scoring, export, protocol/rubric fixtures, protocol addendum | `backend/app/study/**`, `data/study/**`, `backend/tests/test_study_*.py`, `backend/app/services.py`, `backend/app/main.py`, `docs/audit/study-readiness/{PROTOCOL_ADDENDUM,EXPORT_SCHEMA,RESEARCHER_WORKSHEET}.md` | `backend/app/api/routes.py` (svc resolution, gating, router include), `backend/app/domain/scenarios.py`, `backend/app/domain/store.py` (only if needed for seeding without history) |
| W2a interpretation | Codex | §6.4 exact/compound + B4 recovery, §6.3 objective intensity/scope, §6.5 bounded model-first interpretation | `backend/app/agent/{exact,objective,scope,intent,decisions,fallback,schemas,explain}.py`, `backend/tests/test_interpretation_*.py` | `agent/{runner,graph,prompts,validate}.py` |
| W2b personalization | Codex | §6.1 shared cross-game evidence view + Discover ranking + broad chat, §6.2 stageable sensitivity/keybind transfers, §7.2 backend lifecycle/history | `backend/app/domain/{cross_game,recommender,observations,profile,planner}.py`, `backend/app/agent/tools.py`, `backend/tests/test_personalization_*.py`, synthetic fixtures under `backend/tests/fixtures/personalization/` | `domain/proposals.py`, `agent/{runner,graph,prompts,validate}.py`, `api/routes.py`, `data/catalogs/**` (eligibility flags only) |
| W3 frontend | Codex | §4 participant UI and experimenter study panel/results, workspace header, UI event instrumentation, §7.1 resize, §7.3 gating, §7.2 UI, §7.4 UI density | `frontend/**` | – |
| W4 acceptance | after integration | full suites, scripted rehearsal, real-model rehearsals (serialized), independent review | tests only | – |
