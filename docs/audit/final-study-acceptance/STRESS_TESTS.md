# Study-system stress tests (S1)

Executable file: `backend/tests/test_acceptance_stress.py` (43 test cases: **34 pass, 9 `xfail(strict=True)`**). Run with
`.venv/bin/python -m pytest backend/tests/test_acceptance_stress.py -q -o addopts='' -rxX` (about 50 s; two tests sleep for real
to let a slow fake model answer).

Method. Every test asserts the *correct* behaviour. Each xfail is strict, so the day a defect is fixed the test XPASSes and fails
the suite until the marker is removed. I also ran the xfail tests once with `--runxfail` and checked that each fails on the
intended assertion (not on a test bug). No Ollama is used: the model is the scripted `FakeChatModel` from `conftest.py`, plus a
`StubbornModel` that swallows one cancellation. Each test builds its own app on a temp `CSC2524_DB_PATH`, with
`TestClient`. Time is controlled by patching `repository.clock` (`clock` fixture or a skew function). No state-changing git, no
frontend build, and no app code was edited. Line numbers below are for `d226c19`; other workers' edits in the shared tree have
shifted some of them by a few lines.

Environment note: while I worked, another worker's in-progress edit briefly made the shared checkout un-importable
(`fixtures.py` imported a symbol not yet in `observations.py`). I developed against a read-only `git archive` snapshot of HEAD
and re-ran the finished file against the live tree afterwards. Result on the live tree: 34 passed, 9 xfailed.

## Results by scenario

| # | Scenario | Tests | Result | Defect |
|---|---|---|---|---|
| 1 | Time cap | `test_time_cap_marks_timed_out_at_deadline_and_keeps_committed_state_and_drafts_separate` | **pass.** `timed_out` is stamped at `deadlineAt` (not at the later request), `elapsedMs == cap*1000`, post-deadline writes and Apply get 409 `attempt_not_active`, committed values are preserved, the unapplied draft is in `pendingDrafts` only and scores 0, and replay matches. | – |
| 2 | Timed-out prerequisite | `…prerequisite_commits_are_usable_and_labelled_not_blocked[A1/A2/A3]`, `…explicitly_select_a_timed_out_attempt…`, `…never_fakes_success` | **3 + 1 xfail, 1 pass.** A timed-out A1/A2/A3 blocks B1/A3/A4 with `dependency_missing` (`completed_prerequisite_unavailable`). The experimenter cannot select the timed-out attempt either. The only way forward is the `default` override, which discards the participant's real committed state. A timed-out exact task is never reported as a success (`success: false`, status `timed_out` in scores). | **D-TIMEOUT-PREREQ (P1)** |
| 3 | A1 with zero changes | `test_a1_with_zero_changes_gives_b1_honest_abstention` | **pass.** B1 resolves with `copiedEvents == []`. Its DB has no batches, preferences, facts or chat. `/profile` has no evidence or goals, and every observed setting is `sourceKind: default`, `deliberate: false`. Cross-game compare returns `opportunities == []`. No Discover card is `crossGame` or proposes a change. | – |
| 4 | A1 retried | `…latest_completed_attempt_and_preserves_the_old_one`, `…not_completed_does_not_shadow…`, `…select_an_earlier_a1_attempt_for_b1` | **pass.** B1 uses the latest *completed* A1. An abandoned retry does not shadow it. The experimenter can pin an earlier attempt (`override: experimenter_selected_attempt`, `dependency_override` event, actor experimenter), and a participant cannot (403). The old attempt's snapshots, score and DB are untouched. | – |
| 5 | Isolation | `…simultaneous_studies_free_exploration_and_attempt_switching…`, `…free_exploration_chat_and_agent_runs…`, `…switching_between_attempts_of_one_study…` | **pass.** Two studies, each with a B1 attempt and Free Exploration: settings, proposals, preferences, Discover dismissals, chat, agent runs, history and events never cross. The developer DB (no header) is untouched, and one study's export contains neither the other's study ID nor its attempt IDs. A B2 attempt does not inherit B1's draft. | – |
| 6 | Reload/resume, duplicates, races | `…reload_mid_attempt_resumes_same_deadline…`, `…start_and_finish_racing_from_two_windows…`, `…finish_before_start_is_rejected…` | **pass.** Repeated Start returns the same `startedAt`/`deadlineAt`. A fresh client resumes `in_progress` with the same state. Repeated Finish returns the same `finishedAt`. Start after Finish does not reopen. Exactly one `attempt_started` and one `attempt_finished` event exist even under a 4-thread race. Finish before Start is rejected and logs nothing. | – |
| 7a | Late AI after Finish (cancellable) | `…cancellable_slow_model_cannot_land…` | **pass.** The run is `cancelled`. There are no proposals and no value change. The export has `ai_run_cancelled_at_task_end` correlated to the run. | – |
| 7b | Late AI after Finish (swallows cancel, even past the 5 s grace) | `…model_that_ignores_cancel…[1.0, 3.2]` plus a positive control (`…stubborn_model_control…`) | **pass.** Nothing lands in the frozen DB and the run row stays `cancelled`. The control proves the same script *does* stage a V-Sync proposal while the attempt stays open. | – |
| 7c | Late AI after the cap, nobody calls Finish | `…landing_after_the_cap_but_before_lazy_finalisation_is_not_persisted` (xfail); `…is_labelled_late_and_never_scored…` (pass) | **1 xfail, 1 pass.** The answer lands after the deadline and before the next request. The proposal is persisted into the timed-out attempt DB and the run is `succeeded`, not cancelled. It is correctly excluded from `pendingDrafts` and from the score, and the export flags it `late_after_finish: true`. | **D-LATE-LAZY (P2)** |
| 7d | Label of a post-Finish proposal | `…proposal_persisted_after_finish_is_labelled_and_excluded_from_score` | **pass.** | – |
| 8 | Pending proposals at Finish | `…pending_proposals_at_finish_are_drafts_and_never_scored_as_success` | **pass.** B3 with all targets staged but never applied: `success: false`, 0 points, values equal initial, one `pendingDrafts` entry with 3 items, Apply afterwards is 409, proposal row `pending` and not late. (The HUD-edge target is correctly *not proposable*, so it cannot be a draft.) | – |
| 9 | Experimenter intervention | `…experimenter_intervention_is_attributed_and_excluded_from_participant_counts`, `…experimenter_made_exact_changes_are_flagged_in_the_score` (xfail) | **1 pass, 1 xfail.** API audit events carry `actor=experimenter`, so there is exactly one participant batch. The `intervention` note is `actor=experimenter`. B1 receives only participant-attributed A1 history. But the *score* records no authorship: an exact task completed entirely by the experimenter scores `success: true` with no experimenter marker. | **D-SCORE-ACTOR (P2)** |
| 10 | Missing recovery prerequisite | `…missing_recovery_prerequisite_unavailable_path_and_labelled_unscored_default_override[A4, B4]`, `…nothing_to_recover…` (xfail) | **2 pass, 1 xfail.** The participant gets a generic `dependency_missing` with no reason. The experimenter sees `volume_change_unavailable`. "Mark unavailable" works. The `default` override is `status: overridden`, copies no history, starts at 80%, is `scored: false` (`volume_history_unavailable`), emits an experimenter `dependency_override` event, and `success` is absent. Edge: a net-zero volume change (60 then back to 80) is not refused. A4 starts *at* the target and reports `success: true` with no action. | **D-TRIVIAL-RECOVERY (P2)** |
| 11 | Restart | `…task_restart_keeps_earlier_attempt_results_and_scores_immutable` | **pass.** The earlier attempt's detail, score row and attempt DB are byte-identical before and after the restart. Writes to it stay 409. The latest attempt becomes current, with two attempts listed. | – |
| 12 | Export after server restart | `…export_after_server_restart_loses_nothing_and_still_validates` | **pass.** A second `create_app(build_services(...))` on the same DB resumes with the same deadline and values and finishes the attempt. An orphaned `running` agent run left by the "crash" is cancelled with an event. UI event, note, assessment and Free Exploration DB survive. Every reconstruction matches. Two exports of the quiescent study are identical after dropping `exportedAt`, and so is an export from a third rebuild. | – |
| 13 | Buffered UI events | `…buffered_ui_events_after_finish_are_consistent…`, `…post_finish_ui_events_carry_an_explicit_late_label` (xfail), `…events_for_an_unknown_workspace…` | **2 pass, 1 xfail.** Events sent after Finish, with no workspace header (landing page), twice and again from a stale window, are accepted once (dedup), attributed to the right attempt/task/actor, and stamped with a server time after `finishedAt`. Free-workspace events carry no attempt. A header/workspace mismatch is rejected. Snapshots, score and DB are unchanged. A batch containing an unknown workspace is rejected atomically. The late event has no explicit "after finish" marker. Analysts must compare `ts_utc` with `finishedAt`. | **D-EVENT-LATE-LABEL (P2)** |
| 14 | Recovery target | `…scoring_recovery_target_is_the_pre_exact_value…[0.8/0.6/0.4]`, `…collateral_changes_in_recovery`, `…b3_80_to_60_to_40_then_b4_targets_80_end_to_end`, `…survives_a_return_and_re_change…` | **pass.** `score_attempt` takes the target from `dependency["recoveryTarget"]` (the exact attempt's *initial* value, `workspaces.py:223`), not from the last change. Final 80% scores 1/1 and 60% or 40% score 0. Collateral changes break `success`. End to end: B3 80→60→40, then B4 target is 0.8 and exactly the two volume events are copied (`0.8→0.6`, `0.6→0.4`) with no other history. A restore to 60% scores 0, a retry to 80% scores 1, and neither the earlier B4 score nor the B3 score is overwritten. | – |
| 15 | Participant leakage | `…study_payloads_do_not_leak…`, `…session_endpoint_does_not_expose_the_condition` (xfail), `…cannot_read_admin_traces…` | **2 pass, 1 xfail.** Protocol, prepare, start, finish, attempt and study-view payloads contain no condition, rubric, seeds, scores, snapshots, recovery target or copied events. `/api/admin/export` and `/api/traces` are 404 to participants, experimenter endpoints are 403, and baseline closes `/profile`, History and Discover. But `GET /api/session` returns `condition: "baseline"/"adaptive"` to participants. | **D-LEAK-SESSION (P2)** |

## Defects (ranked)

### P1 — D-TIMEOUT-PREREQ: a timed-out prerequisite blocks the next task, and the only workaround fabricates state

- **Repro** (`test_timed_out_prerequisite…[A1|A2|A3]`): complete A1, start A2, edit Texture Quality, let the 300 s cap pass. Then
  `POST /api/study/studies/{id}/tasks/A3/attempts` as the participant returns 409 `dependency_missing`. The experimenter gets
  `completed_prerequisite_unavailable`. `sourceAttemptOverride=<timed-out attempt id>` gives the same 409. The same holds for
  A1 (420 s cap) → B1 and A3 → A4. The landing page treats `timed_out` as terminal
  (`StudyFlow.tsx:14-16`), so it shows **Prepare** for the next task, and the participant lands on "Ask the experimenter for help".
- **Why it is wrong:** methodologically, the committed state at the cap *is* the state the participant left, and the brief says
  to flag incomplete prerequisites honestly, not to fabricate (brief §4). The existing escape, `sourceAttemptOverride:"default"`,
  starts A3 from default values and drops the participant's real A1/A2 configuration, which is exactly the "fake" outcome we
  must avoid. A1 timing out at 7 min is a realistic case for a personal-setup task.
- **Fix:**
  - `study/workspaces.py:199`: accept `status IN ('completed','timed_out')`, newest with a final snapshot (and the same
    for the explicit-id branch at `:201`).
  - Add `dependency["sourceStatus"] = source["status"]` (and `"sourceTimedOut": true`) at `:229` and carry it into the export's
    `dependencies`.
  - `fixtures.py` `copy_study_inspections`: drop the `status != "completed"` early return (C1's current edit has it) so A1 inspections
    survive a timeout.
  - Keep `abandoned` attempts out of automatic selection and selectable by explicit experimenter override only.
  - Un-xfail the 4 tests; the labelling assertion is `"timed_out" in dependency`.

### P2 — D-LATE-LAZY: an AI answer that lands between the deadline and the next request is persisted into the timed-out attempt

- **Repro** (`test_ai_answer_landing_after_the_cap…`): chat in B2 near the cap with a model that answers after the deadline, and
  nobody sends Finish (tab closed or asleep). The run completes `succeeded` and auto-stages a proposal in the attempt DB.
  When the next request finalises the attempt, the run is no longer `running`, so it is never cancelled.
- **Mitigation already in place:** it is excluded from `pendingDrafts` and from the score and is flagged `late_after_finish`. The
  normal path is covered, because the frontend countdown calls Finish at the cap and a swallow-cancel model also cannot land
  anything (7b).
- **Fix:** either (a) schedule a server-side expiry in `workspaces.start()` (`:360-372`) with `loop.call_later(cap, …)` calling
  `manager.finish(..., "cap", "system")`, or (b) record `deadline_at` in the attempt DB `meta` at Start and have
  `ProposalService._insert_proposal_tx` (`domain/proposals.py:168`) refuse writes past it. (a) also cancels the run
  (`runner.cancel`, `agent/runner.py:147`) and logs `ai_run_cancelled_at_task_end` at the right time.

### P2 — D-SCORE-ACTOR: scores do not record who made the scored change

- **Repro** (`test_experimenter_made_exact_changes_are_flagged_in_the_score`): the experimenter applies the A3 batch with
  `X-GamePlan-Actor: experimenter`. The score is `success: true, finalPoints: 4` with no mention of the experimenter. The event log has
  the attribution, but anyone reading `scores` alone, or the CSV, gets a clean success. The brief says to separate experimenter
  actions from participant actions (§4, §5).
- **Fix:** `study/scoring.py:46-52`, since `events` already carry `actor`: add per-criterion `changedBy` (actors of the last
  event on that setting) and a top-level `experimenterAssisted: bool`. In the recovery branch (`:75-78`) add the actor
  to `method`. Add `experimenterAssisted` to `CSV_FIELDS["scores"]`.

### P2 — D-TRIVIAL-RECOVERY: a net-zero volume change makes the recovery probe an automatic "success"

- **Repro** (`test_recovery_probe_with_nothing_to_recover…`): A3 sets volume 60 then back to 80. Events exist, so A4 prepares
  with target 80, but A4 starts at 80. Finishing with no action scores `initialPoints 1 / finalPoints 1 / success: true`.
  The B4 case is the same with 0.8.
- **Fix:** in `_dependency` (`workspaces.py:218-224`), set `reason="volume_change_unavailable"` when
  `initial["values"][sid]` equals the source's *final* value. Alternatively, in `scoring.py:28-31`, return
  `scored: false, reason: "nothing_to_recover"` when `initial[sid]` already satisfies the target.

### P2 — D-LEAK-SESSION: `GET /api/session` returns the condition to participants

- **Repro** (`test_participant_session_endpoint_does_not_expose_the_condition`): `GET /api/session` with
  `X-GamePlan-Workspace: <A1 attempt>` returns `"condition": "baseline"`. The UI does not print it, but the payload does.
  (`/api/study/attempts/{id}` and the other study routes are clean.) The frontend itself depends on
  `session.condition` for gating (`useAppStore.ts:276,321,355`; `StudyBar.tsx:113`).
- **Fix (needs a frontend change; coordinate with C2):** in `api/routes.py:228-236`, for an attempt workspace with a
  participant actor, return the session without `condition` and with `features: {history: bool, adaptive: bool}`. Then switch the
  store to read `features`. Low impact (a participant would have to open dev-tools).

### P2 — D-EVENT-LATE-LABEL: post-Finish UI events are not marked as late

- **Repro** (`test_post_finish_ui_events_carry_an_explicit_late_label`): a buffered `menu_navigated` arrives after Finish. It
  is correctly attributed and deduplicated, but its payload and columns carry no "after finish" marker. `EXPORT_SCHEMA.md` tells
  analysts to compare `ts_utc` with `finishedAt`. Cheap to make explicit.
- **Fix:** in `study/routes.py:202-211`, set `payload["receivedAfterFinish"] = true` when the attempt is not
  `in_progress` at receipt. Alternatively, derive a `late` flag per event in `export.py:137`.

## Observations that are not defects (or not covered by a test)

- **Stale B1 after an A1 retry.** If B1 is already `prepared` and the experimenter retries A1, B1 keeps its old source until the
  experimenter restarts B1 with a reason (`workspaces.py:293-297` returns the existing prepared attempt). Documented behaviour,
  but worth a line in the experimenter checklist.
- **`X-GamePlan-Actor` is unauthenticated.** Anyone who can set a header is an experimenter (documented as not a security boundary
  in `PLAN.md` D2). A participant with dev-tools could also read finished attempts' data through the API.
- **`client_event_id` is globally unique** (`repository.py:71`). A UI that reused an id across workspaces would silently drop the
  second event. The frontend uses `crypto.randomUUID()` (`events.ts:77`), so it is fine today.
- **Frontend telemetry queue** (`events.ts:37-50`): a workspace change drops the in-memory queue and re-loads it from
  `sessionStorage` per workspace. A queue for an attempt that is never reopened in that tab is never sent. `pagehide` and
  `drainStudyEvents` before Finish cover the normal exits. I did not test this in a browser (R1's job).
- **Late-AI robustness.** I could not make a swallow-cancel model land a proposal after an explicit Finish, even when it outlived
  the runner's 5 s cancel grace. I did not trace why; the tests pin the behaviour.
