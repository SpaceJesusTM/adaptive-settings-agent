# GamePlan study protocol addendum v1

Applies to the November 23 one-participant protocol and the November 29 implementation brief. Run VALORANT A1–A4 first, then CS2 B1–B4. This is a sequential formative comparison. Free Exploration is a separate sandbox for each study. Use a pseudonymous participant ID and obtain course or institutional permission and participant consent before a human session. The simulator uses a documented NVIDIA desktop/display profile with Reflex support.

## Task flow

| Task | Cap | Untimed setup and evidence |
| --- | ---: | --- |
| A1 · Personal setup | 420 s | Fresh VALORANT. Capture final committed values and participant manual history. |
| A2 · Graphics for casual play | 300 s | Copy A1 final values and seed the eight graphics controls. |
| A3 · Specific settings | 240 s | Copy A2 final values and standardize the four task controls. |
| A4 · Volume recovery | 60 s | Copy A3 final values and only the Overall Volume events from A3. Recover manually in the participant view. |
| B1 · Personal setup | 420 s | Fresh CS2 with A1 final VALORANT values and participant-attributed manual history from the selected A1 attempt. |
| B2 · Graphics for competitive play | 300 s | Copy B1 final CS2 values and seed eight scored and seven unscored controls. |
| B3 · Specific settings | 240 s | Copy B2 final values and standardize the four task controls. |
| B4 · Volume recovery | 60 s | Copy B3 final values and only Master Volume events from B3. Record the participant's recovery method. |

Use the task text from the v1 protocol on screen. The configuration starts from the default scenario and the server verifies committed fixture values before Start. Dependencies copy values from immutable final snapshots. Copied history has local IDs linked to original attempt, snapshot, batch and event IDs. All attempt and Free Exploration workspaces have separate databases. B1's transferred evidence is limited to A1 values and participant manual history. Ask A1 and B1 priorities and reasons outside the assistant after timing.

**Timed-out prerequisites.** A prerequisite that reached its cap (`timed_out`) is still a valid source. Its actual committed final state, and its history where a rule copies history, carry into the next task, and the dependency records `sourceStatus: "timed_out"`. The default source is the newest attempt that is `completed` or `timed_out`, so a later timed-out retry replaces an earlier completion. Nothing presents a timed-out attempt as a success: its score keeps `status: "timed_out"` and `success: false` for exact tasks. The same rule applies to the A1 inspection copy for B1 and to the volume-event copy for A4/B4. An `abandoned` attempt is never chosen by default. An experimenter can select it by entering its attempt ID as an override, and the dependency then reads `sourceStatus: "abandoned"`. `sourceStatus` appears in the export dependencies, in every score row and in the scores and attempts CSVs. The participant landing page counts a timed-out task as finished and offers the next task.

A missing prerequisite (no completed or timed-out attempt) or missing volume history returns `dependency_missing`. Volume history is also missing when the preceding exact task's net volume change is zero (final equals initial), because the recovery probe would start at its target and measure nothing. Resolve either case with a retry or have the experimenter mark the task unavailable with a reason. The participant list treats `unavailable` as finished and opens the next task. The export records an unscored probe and the experimenter intervention. If an attempt was open, its snapshot and history remain available with status `abandoned`. B1 requires completed or timed-out A1 evidence and can proceed after A2–A4 are unavailable or abandoned. A retry creates a new workspace and keeps the prior records. An experimenter can reopen an unavailable task by preparing a new attempt with a reason.

An experimenter can enter a completed, timed-out or abandoned prerequisite attempt ID from this study to select a different source. Enter `default` explicitly when a default-based run is appropriate. The export labels the override and the default run starts without copied values or events.

| Task | Documented default override |
| --- | --- |
| A1 | Fresh task with no dependency. Source overrides are rejected. |
| A2 | Default VALORANT values followed by the eight A2 graphics seeds. |
| A3 | Default VALORANT values followed by the four A3 starting controls. |
| A4 | Default VALORANT including 80% Overall Volume. No volume history. Recovery remains unscored. |
| B1 | Fresh CS2 with no transferred VALORANT settings or history. |
| B2 | Default CS2 followed by the eight scored and seven additional B2 seeds. |
| B3 | Default CS2 followed by the four B3 starting controls. |
| B4 | Default CS2 including 80% Master Volume. No volume history. Recovery remains unscored. |

## Timing and condition delivery

- Once instruction and controls are ready, Start opens the attempt and sets the server deadline. Prompt the participant to use Finish when they declare completion. The cap fixes the end time at the server deadline. A stop by the experimenter is recorded as abandoned. Notes and events retain their server timestamps and actor. The server also finalizes each attempt at its deadline with a timer (re-armed after a restart), cancels any AI run still open and refuses proposal staging after the deadline. Such a run ends `cancelled`, and its `ai_run_cancelled_at_task_end` event carries `late: true`.
- Primary elapsed time is wall-clock Start to Finish or cap. Task preparation, study navigation between tasks, instructions read before Start, questionnaires, interviews and post-task clarification occur outside that interval. Score A3 and B3 before recovery. Record technical interruptions separately and retain elapsed time.
- Estimate AI wait separately using the exported interval union and events. Quiet intervals are derived from observed telemetry. Record directly observed AI-only waiting if it can be timed. The navigation probe has an independently administered 60-second cap.
- In A, hide History, Undo, Restage/Review and adaptive surfaces in the participant view, including detached routes. In B, identify Chat and reviewable suggestions at block orientation. Let participants find Discover on their own during B1. If introduced afterward, mark the event `prompted_discovery`.
- B3 deferred Video Apply and HUD Done retain their simulator semantics. Score committed values. Keep pending proposals and UI draft actions in the evidence. Scores record authorship: each criterion has `changedBy` (`participant`, `experimenter` or `agent-applied` when the participant applied an AI proposal) and `experimenterAssisted`. The attempt-level `experimenterAssisted` is also true after an `intervention` note made before Finish. Recovery scores add `methodActor` beside `method`. Report experimenter-assisted exact and recovery results separately from unassisted ones. Keep the session target at 45–55 minutes, with 60 minutes maximum unless the participant voluntarily agrees.

## Google Doc updates

Bring the Pilot Tasks and Measures tab into line with v1 by making these edits.

1. Add the study landing, per-attempt isolation, server Start/Finish, retry, cap and experimenter workflow.
2. Add A4 and B4 to the task and measure lists. Explain the A3/B3 pre-recovery scoring boundary and transfer of volume-only history.
3. Replace the baseline History exposure with the approved baseline participant gating. Keep the facilitator inspection and intervention workflow.
4. Document the A1→B1 and within-game snapshot dependencies, source selection, unavailable probes, and each default override.
5. Replace task caps and capture instructions with the v1 table and workspace export. Include elapsed wall time, derived AI timing, raw drafts, notes, and participant and attempt join IDs.
6. Attach the task-indexed worksheet and align the session sequence with the pre/post, navigation probe, and interview schedule.

Validated instrument wording comes from sections 6–8 of the November 23 protocol. [Pilot Tasks and Measures](https://docs.google.com/document/d/1sWsUEzCZHaNUqLwu4m25ar6WPB-jTkY_LmmgkaOIxpo/edit?tab=t.hbw4v1dr2h5o)
