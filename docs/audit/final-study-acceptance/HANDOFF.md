# Final study-acceptance handoff

The candidate is **feat/final-study-acceptance**. Use **legacy reasoning**, **current Discover**, and **gemma4:12b-it-q4_K_M** for the final personal rehearsal. The candidate is ready for that rehearsal. Confirm the instrument wording, your own walkthrough and course approval before freezing the participant build. The [study-readiness handoff](../study-readiness/HANDOFF.md) describes the prior candidate. This report supersedes its status and test counts.

## Start on the Mac

```sh
cd "/Users/samuelruo/Desktop/U of T/Fall 2026/CSC2524/csc2524-prototype/adaptive-settings-agent"
.venv/bin/python scripts/dev.py --serve
```

Open **http://127.0.0.1:20865/**. Stop with **Ctrl+C** in the launch terminal. The machine-local configuration uses **data/local/candidate/gameplan.db**, with the study registry and per-attempt databases in **data/local/candidate/studies/**. Copy the study directory while GamePlan is stopped for a local backup. The older walkthrough checkout at port 20765 is the independent **4f6791b** rollback path. Desktop setup and benchmarking commands are in [the earlier real-model rehearsal](../study-readiness/evidence/integrated_real_model_rehearsal.md).

1. Open **Experimenter**, choose **Simulated rehearsal** for your rehearsal ID, create it, and click **Open participant tasks**. Keep that study URL to resume. Use a fresh ID for each separate rehearsal.
2. Work through the task list with **Prepare → Start task → I'm done**. The timer starts after preparation. A finished attempt retains its own snapshot. A retry creates a new attempt and keeps the first. B1 obtains only the designated A1 evidence, and B4 uses the designated B3 recovery boundary.
3. Under **Experimenter**, view attempt details, record notes with their actual intervention type, and download complete JSON and the relevant CSV tables. Keep these files private. Use the [protocol addendum](../study-readiness/PROTOCOL_ADDENDUM.md) and [researcher worksheet](../study-readiness/RESEARCHER_WORKSHEET.md) with their study, task and attempt join keys.

## What changed

| Item | Integrated result |
| --- | --- |
| 1. Workspace resize | Drag and keyboard resizing with saved height. Browser regression also covers detached workspace behavior. |
| 2. Discover and History | Checks, staging, and matching edits applied through other routes resolve active cards. History preserves a read-only revisit and applied change details. |
| 3. Baseline gating | Participant baseline hides adaptive features and History. The server enforces the restriction within a study attempt. |
| 4. Reconstructable records | Added data kind and build identity, automatic request attribution, telemetry gaps, and a proposal-item ledger. A1 inspection evidence remains tentative and traceable. |
| 5. Cross-game personalization | B1 uses the designated A1 manual history and meaningful inspections within that attempt's window. Free Exploration and intervening tasks are independent. |
| 6. Personal controls | Stageable grounded sensitivity and supported keybinds with collision checks. Some controls, including HUD Edge Positions, use the canonical manual UI. |
| 7. Discover ranking | Broad transfer draws from actual edits across categories. The final B1 replay showed four cross-game cards from the synthetic A1 history. |
| 8. Explanations | Concise main rationale, visible personal evidence, and optional technical details. Duplicate evidence is suppressed. The FPS explanation distinguishes game rendering from display refresh. |
| 9. Objective scope | Retains useful visibility aids for a mixed competitive goal and preserves explicitly protected controls. Extreme-FPS and mixed-goal evidence is in [the model comparison](MODEL_FIRST.md). |
| 10. Exact requests and recovery | Round-trip status reads current settings and pending items after Apply. Recovery uses the start of the preceding exact task, including when a control was adjusted multiple times. |
| 11. Model-first interpretation | Improved and tested as an optional mode. Its recorded gains come from narrow probes. Keep **legacy** for the rehearsal given the broader verified path and the interrupted semantic browser reversal. |
| 12. Study lifecycle | Versioned eight-task flow, timed attempts, partial prerequisite state, retry, isolation, late-response safeguards and reconstructable exports. |

For the original defects and scoring methods, see the [requirements matrix](REQUIREMENTS_MATRIX.md), [stress tests](STRESS_TESTS.md), [full browser runner report](RUNNER_REPORT.md), and [independent reviewer report](REVIEWER_REPORT.md). These reports retain the checkpoints they actually tested.

## Final verification

- Backend pytest passed **345** tests, with **one** skip for assistant-applied recovery in baseline A3. Vitest passed **72**, type check and production build passed, and Chrome Playwright passed **29**.
- The frozen benchmark, whose expectations are preserved, passed **97/100** with zero harness errors and zero unauthorized committed writes. Two old B1 assertions expect inspection-only cards where approved transfer now offers stageable edits. The third is the existing strict B2 all-eight criterion.
- The complete scripted rehearsal ran all **eight** tasks. The standalone verifier compared the export with the attempt databases and study registry, reconstructed all eight final snapshots, and found no errors.
- The targeted API rehearsal used real local Gemma where inference was needed, on the M4 Mac with legacy mode. B1 staged V-Sync, sensitivity, MSAA and Master Volume for review in **17.0 s**. B2 took **74.1 s** and scored **7/8** after explicit Apply, with protected settings preserved. No chat turn changed committed settings.
- B3 staged radar rotation, Show ping and Master Volume, and identified the **0.85** HUD step. The API rehearsal wrote the HUD setting directly. The earlier browser rehearsal and the automated browser suite each exercised the actual **HUD Edge Positions → Done** action.
- B4 restored only Master Volume from **40% to 80%** after a recorded **80% → 60% → 40%** chain. The previous B3 score stayed **4/4**. These exact operations used the rules fast path with Ollama available.
- That replay found a fresh B3 failure. The wording “Which of the requested changes are done now?” was missing from the prior-request matcher, so Gemma claimed applied items were still pending. The fix routes this family of read-only questions to the live settings and proposal check. The actual retry reported the three applied settings and only the HUD step as outstanding in **5 ms**, with zero new staged items. A regression assertion covers this wording and a second independent phrasing.
- The standalone verifier also exposed an export audit edge case. The response body for the eight-item B2 Apply was intentionally omitted for size, but the audit receipt still linked the change batch. The verifier now uses those recorded batch links and preserves the check that every applied item joins to its commit. A regression test covers two partial applies with omitted bodies. The independent replay then passed on all **ten** archived attempts, including the B3 and B4 retries.
- On port **20865**, the built app, catalogue, isolated disposable database, and Ollama model status passed startup checks. The rehearsal used a disposable database. Model availability and inference were checked separately from the scripted study lifecycle.

Reproduce the offline ledger check from the repository root.

```sh
scratch=$(mktemp -d)
.venv/bin/python scripts/study_rehearsal.py --out "$scratch/export.json" --keep-db "$scratch/db"
.venv/bin/python scripts/verify_study_export.py "$scratch/export.json" "$scratch/db" --source .
```

## Open items for the final personal rehearsal

- The full browser rehearsal used a Claude runner and a separate Codex reviewer on the earlier frozen snapshot. The reversed, post-fix Codex browser run finished A1–A4 and started B1 before interruption. Codex completed this handoff directly using the full scripted run, independent reconstruction, browser regression, and targeted real-model API checks above. The exact latest build has not completed a second full natural browser run.
- The private morning walkthrough export was unavailable within the authorized locations. The final B1 replay used the documented synthetic history. Participant learning, naturally occurring Discover use, and desktop latency remain unmeasured.
- A4 uses the value immediately before A3, which the fixture seeds to 80%. The first browser rehearsal recalled the earlier A1 value instead. In the second rehearsal, the runner used the value observed immediately before editing A3 and succeeded. Keep this distinction in facilitator notes and check it during your own rehearsal. The rubric was preserved.
- The [worksheet](../study-readiness/RESEARCHER_WORKSHEET.md) carries the researcher-administered measures. The Google Doc changes in the protocol addendum remain separate from this code pass.

In your final personal run, prioritize the A1-to-B1 evidence transfer and keybind conflict, B3 Apply followed by the status question and HUD **Done**, B4 volume-only recovery, and one complete export. Then check the baseline history restriction and detached workspace behavior. Rehearsals are development evidence.
