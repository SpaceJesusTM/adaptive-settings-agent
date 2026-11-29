# GamePlan study export v1

Download the experimenter JSON at `GET /api/study/studies/{studyId}/export`. CSV is available at `export.csv?table=attempts`, `events` or `scores`. Use the complete JSON for replay and raw analyses. Keep these files local and outside Git.

## Record layout

| Key | Contents |
| --- | --- |
| `manifest` | Export version/time, protocol and rubric versions, Git HEAD captured at study creation, model tag, reasoning/discovery policies, chat-history flag, scenario IDs and simulated hardware. Git HEAD identifies the commit and does not identify dirty working-tree edits. |
| `study`, `protocol`, `attempts` | Pseudonymous study metadata, versioned task definitions, attempts with condition, actor, timestamps, elapsed milliseconds, restart and finish reason, and derived AI timing. |
| `dependencies` | Attempt-keyed linkage to source attempt and final snapshot, status, override/missing reason where applicable, and mappings from copied batch/event IDs to original IDs. Recovery includes the exact preceding attempt's initial volume. |
| `snapshots` | Initial and final server-confirmed values in the task game with snapshot ID, capture time and change-ledger cursor. Final `pendingDrafts` contains pending server proposals and their pending items. Local Video/HUD drafts are recorded through UI telemetry. |
| `scores` | Attempt-keyed rubric version, raw before/after, per-control scores, summaries, and protected or unintended changes. Personal setup and recovery without evidence have `scored: false`. |
| `unavailableTasks` | Experimenter decisions with task, reason, recorded time, optional prior attempt, and `clearedAt` if reopened. Active decisions also appear in `scores` with `attemptId: null`, `status: "unavailable"`, `scored: false` and `reason: "probe_unavailable"`. |
| `events`, `notes`, `assessments` | Ordered events, experimenter observations and raw instrument responses. Attach to `studyId`, `taskId`, and `attemptId` where applicable. |
| `attemptDatabases`, `freeWorkspaceDatabase` | Raw simulator tables grouped by workspace. They include settings, profile and evidence, history, proposals, items, chat, agent runs, Discover, and dismissals. The Free Exploration database is null until used. Proposal rows carry `late_after_finish`. |
| `validation.reconstruction` | Attempt-keyed replay result with final-value differences and old-value chain discrepancies. A null result indicates the attempt has no final snapshot. |

Study API payloads use camel case. Raw event and database rows retain SQL column names. Fields ending in `_json` carry JSON strings. CSV serializes structured cells as JSON text and prefixes formula-like scalar text with a single quote.

## Event fields and sources

- `seq` is append order. `event_id` identifies the event and `ts_utc` is server UTC. `client_ts` is the supplied UI timestamp. `client_event_id` is globally unique when supplied and repeats are deduplicated. `client_window_id` comes from the input event, lifecycle request, or `X-GamePlan-Client-Window`.
- `study_id`, `task_id`, `attempt_id`, `workspace_id`, `game`, and `condition` identify context. Task and attempt IDs are null for Free Exploration. `actor` identifies participant, experimenter, system or agent. `source` names the recording layer. `correlation_id` links identifiers such as proposals, cards, batches, AI runs, notes or assessments. `setting_id`, `before_json` and `after_json` identify a single change where directly available.
- `lifecycle` records study creation, attempt preparation, start, finish, missing dependencies, explicit overrides and `ai_run_cancelled_at_task_end`. It also records `intervention` events for marking tasks unavailable and reopening them, correlated by `unavailabilityId`. A timeout's effective `finishedAt` is its deadline even when the server appends the event later. `study_fixture` records seeds and copied-evidence provenance separately from manual history.
- `api` records canonical mutation requests plus search and cross-game compare reads. `payload_json` contains method, route, query, bounded request body, HTTP status, response identifiers and committed change event/batch IDs. Viewing a run's status through polling is excluded from the event counts. With chat-history storage off, chat message content is omitted from audit bodies and verbatim message rows, goal excerpts, tool payloads and result text are omitted from the export.
- `ui` records `menu_navigated`, search and jump, `setting_inspected`, Discover render/view/action, workspace and review actions, Video Apply/Discard, HUD Done, draft edits and proposal selection/apply/reject. The event producer supplies the names and detail payload. Arrival after Finish can reflect buffered delivery. Use client timestamp, attempt bounds and window IDs when interpreting sequence.
- `note` records notes, hints, interventions, interruptions and prompted discovery. `assessment` records instrument submission. Use `correlation_id` to find the full note or response row.

## Counting and replay

1. Count one committed action per distinct participant-attributed change batch. Count affected settings from its change events. A preset, multi-edit manual submission or proposal application is one batch. Undo is its own action. Exclude initialization, copied batches, no-ops, idempotent replay, rejected actions and drafts. Use separate participant and experimenter counts. Record attempted apply, rejection and actual commits using their distinct UI/API records.
2. Join proposals with items, AI runs and applied batches to distinguish unchanged acceptance, edited acceptance, rejection, ignored or unresolved, and manual guidance. Pending server items at Finish are preserved. A Discover render indicates exposure opportunity. The viewed event records measured visibility and cannot establish attention. Deliberate inspection records interest or uncertainty. Returned-to-prior values may be exploratory.
3. AI timing is derived within Start–Finish. Clip each `agent_runs` interval to the task window and merge overlaps. `aiPendingMs` sums the merged intervals. `aiPendingWithoutParticipantEventsMs` sums merged intervals with no logged participant UI or audited API timestamp strictly inside. For UI use a valid client timestamp within the task and no later than receipt, otherwise use server receipt. Neither measure proves active or idle time. Capture technical interruption and observed wait separately.
4. For replay, copy the initial snapshot's `values` map. Apply the attempt game's `change_events` in ascending `change_rowid`, after the initial cursor and through the final cursor, checking each `old_value_json` before applying its `new_value_json`. Compare the result to the frozen final snapshot. Ignore copied-evidence rows before the initial cursor and commits after the final cursor. Late proposals stay in the export and are excluded from scoring. Replay is read-only.
5. For A2/B2 protect all audio, crosshair, keybind/control-tab settings, VALORANT's General > Mouse and General team-color crosshair setting, and both games' Video resolution and aspect ratio controls. A final difference is a protected-setting violation. Each committed protected change is a process violation with setting, event, actor and restored-by-finish status. Treat drafts and transient exploration separately. Derived presets receive no independent points.
6. Goal controls score 1, 0.5, or 0 using the v1 rubric. Exact tasks succeed at 4/4 and zero unintended final differences. Recovery succeeds when the task volume equals the preceding exact attempt's initial volume and all other committed values match the recovery attempt's initial snapshot. Compare raw values and retain original exact-task scores.

## Scripted rehearsal

Run `.venv/bin/python scripts/study_rehearsal.py --out /tmp/gameplan-study-rehearsal.json` to exercise all eight tasks with deterministic API actions and replay the saved export. Without `--out`, the command prints a new path under the system temporary directory. The export's `manifest.dataKind` is `scripted_rehearsal`. Keep these records out of participant analyses.
