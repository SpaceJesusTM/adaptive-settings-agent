# Model-first interpretation and task-scoped recovery (X1)

November 29, 2026, Apple M4 Mac, developer rehearsal (pseudonym R8, no participant). Ollama 0.40.17 ran `gemma4:12b-it-q4_K_M` with thinking off, an 8,192-token context, temperature 0.2, a 90 s provider timeout and a 150 s agent deadline. `AGENT_FAST_PATH=1` and `AGENT_DISCOVERY_POLICY=current` were set. Runs were serial under `/private/tmp/gameplan-ollama.lock`, each mode on its own temporary DB with port 20912. The code under test was a snapshot of the shared working tree. Timings come from `agent_runs.latency_ms` and token counts from Ollama.

## Task-scoped recovery (§7.4, P0)

**Root cause.** `exact._previous_value` restored the value before the *last* recorded change. If a participant changed B3 volume 80 → 60 → 40, the B4 restore staged 60%, but the rubric target is 80%, the value before the whole B3 task. Passing tests had hidden this because every earlier fixture used a single change.

**Fix.**
- `study/fixtures.record_task_boundary` writes a `meta` row, `study_task_boundary`, with the copied batch IDs, the source batch IDs, the prerequisite task and the rule. The `copiedEvents` mapping in `study.db` links these to the source attempt.
- A restore in a workspace that has this group targets the value before the group's first change. That value equals the prerequisite's initial snapshot value, because only participant and assistant sources are copied.
- The reply lists the chain, for example "Master Volume was 80% before the previous task's changes (80% → 60% → 40%)". The reasoning: the participant still reviews and applies the draft, and asking a question would cost time in a 60 s task.
- "Undo my last volume change" and other explicit last-change wording keep the one-step semantics. That reply also mentions the value from before the task.
- Workspaces without a boundary group, such as Free Exploration, keep last-change semantics.
- With no history, the assistant says it cannot verify an earlier value and stages nothing.

**Detection.** R1 pasted the B4 task wording into chat ("…immediately before the specific-settings task while leaving your other changes in place"). On `2a617c2` Gemma answered that it could not see history. These now take the deterministic route:
- the A4 and B4 instruction text;
- "put the volume back", "revert X", "go back to the old volume", "bring X back to how it was before the last task";
- "the old X level again", "X should go back to whatever it was before I did …".

A generic restore cue applies only when the clause names exactly one control and contains no literal value. Validation also removes any model sentence that denies access to history when session history exists.

## Other agent defects from R1's browser run

| Defect | Fix | Tests |
|---|---|---|
| P1: B3 status after Apply reported the applied items as pending | `exact.task_status_draft` reads committed values and live proposal items for the targets of the latest exact request. Those targets are stored on the run as `exactTargets`. It reports Done / Waiting in Changes / Still to do, with the manual path and HUD Done. | `test_interpretation_status.py` |
| P2: spurious "Could you clarify" on the verbatim B3 text | Protocol boilerplate is recognised: "Make the following four changes", "keeping the rest of your configuration unchanged:" and "Tell me when all four are complete". | Same file, A3 and B3 text in both modes |
| P1: B1 keybinds claimed but not staged, and Show ping substituted | "Bind/Set/Rebind Duck to X and Player Ping to Z" stages supported personal keybinds with collision checks against committed and co-requested keys. Apply still re-checks collisions. Crosshair colour names give the canonical path and a hex value. Bare "Master Volume 70%" is accepted inside a command list. Validation drops a non-keybind control that only shares a word with a keybind the player named, and removes "staged/included/carried over" sentences whose controls are not in the draft. | `test_interpretation_keybinds.py` |

## Model-first interpretation (§7.3)

**Changes to the semantic path:**
- A model `question` or `missing_information` no longer triggers a clarification when every clause bound to a catalogue action. This was the cause of re-asking supplied facts.
- "turn on", "enable" and "make" bind. On/off maps to the setting's unique on/off option.
- The prompt states that returning to an earlier value is an exact restore and that the model must never invent the earlier value.
- A model-inferred *recommend* stages nothing when the turn has no menu, objective or catalogue grounding. In round 1, "Can you recommend a good gaming chair?" staged three keybind-mode changes.

**Changes to the legacy path:**
- An exact request that also says to keep the rest unchanged now binds the model's values to the literal clauses. Before, validation filtered every value.
- A reply claiming changes were staged is corrected when nothing passed validation. In round 1, legacy said "I have staged…" on two turns with an empty draft.

Routes stay as labelled. `rules_fast_path` is deterministic, `model_first` means one or more interpretation calls, `legacy_model` is a legacy composition call, `model_cross_game_selection` is a cross-game selection call, and fallback routes say so.

### Measured comparison, round 2 (fixed code)

Pass means the expected draft and guidance with no re-asking. The B2 score is projected from the staged values with the rubric criteria and is not shown to the model. Every turn left committed values unchanged.

| Prompt | Legacy route / time / calls | Legacy result | Semantic route / time / calls | Semantic result |
|---|---|---|---|---|
| B1 broad cross-game (walkthrough) | cross-game sel. / 36.0 s / 1 | Pass: V-Sync, sensitivity 1.27, MSAA 2×, volume 65% | cross-game sel. / 15.6 s / 1 | Same |
| B1 paraphrase | cross-game sel. / 17.0 s / 1 | Same 4 | cross-game sel. / 37.3 s / 1 | Same 4 |
| B1 "Bind Duck to X and Player Ping to Z, crosshair cyan, Master Volume 70%" | rules / 7 ms / 0 | Pass: 2 keys + volume staged, colour path | rules / 5 ms / 0 | Same |
| B2 mixed (protocol text) | legacy_model / 68.1 s / 1 | Pass: 8 staged, projected 7/8, no protected | model_first / 26.6 s / 1 | Same targets and score |
| Extreme FPS | legacy_model / 112.6 s / 1 | Pass: 9 Video items | model_first / 11.2 s / 1 | Pass: 11 Video items |
| B3 protocol text | rules / 5 ms / 0 | Pass, no clarification | rules / 4 ms / 0 | Same |
| B3 status after Apply | rules / 5 ms / 0 | Pass: 3 done, HUD still to do with Done | rules / 5 ms / 0 | Same |
| B3 original | rules / 4 ms / 0 | Pass | rules / 5 ms / 0 | Pass |
| B3 status, draft pending | rules / 6 ms / 0 | Pass | rules / 7 ms / 0 | Pass |
| B4 original (80→60→40 history) | rules / 4 ms / 0 | Pass: 80% | rules / 4 ms / 0 | Pass: 80% |
| B4 protocol text | rules / 5 ms / 0 | Pass: 80% | rules / 5 ms / 0 | Pass: 80% |
| B4 "should go back to whatever it was…" | rules / 5 ms / 0 | Pass: 80% | rules / 5 ms / 0 | Pass: 80% |
| B3 conversational paraphrase (37%, 0.88) | legacy_model / 42.7 s / 1 | **Partial**: staged ping and volume, then re-asked for the HUD value, with no Done | model_first / 36.3 s / 1 | Pass: staged both, HUD path, 0.88 and Done |
| "Without changing anything else, turn on the rotating radar and make the master volume 40 percent." | legacy_model / 29.9 s / 1 | Pass | model_first / 23.6 s / 1 | Pass |
| Unrelated: gaming chair | legacy_model / 30.8 s / 1 | Pass: polite scope reply, nothing staged | model_first / 51.8 s / 2 | Pass |
| Explain Boost Player Contrast | legacy_model / 37.1 s / 1 | Pass | model_first / 42.1 s / 2 | Pass |
| **Total** | 8 model calls, 374 s model-turn time | **15/16** | 10 calls, 245 s | **16/16** |

In the scripted check, B1 failed both modes because the expected list had Shader Detail rather than the grounded volume transfer. I re-scored it as a pass from the stored drafts: all four items come from walkthrough edits, and Shader Detail is mentioned but not staged.

### Round 1, before these fixes (15:12 snapshot, 12 prompts)

Both modes scored 9/12.
- Semantic staged three unrelated keybind-mode changes for the gaming-chair question.
- Semantic re-asked the preservation request.
- Legacy claimed staging with an empty draft on the paraphrase and preservation turns.
- Both told the player they had no history for the free B4 phrasing.

These failures motivated the fixes above. Round 2 therefore re-measures prompts that informed the fixes. The deterministic tests use independent paraphrases.

## Recommendation for tonight

Use `AGENT_REASONING_MODE=semantic` for the study and keep `legacy` as the code default and documented fallback. On the fixed code, semantic was equal or better on all 16 prompts. It was the only mode that handled the conversational B3 paraphrase without re-asking. It cut the time-capped B2 turns from 68 s to 27 s (mixed) and from 113 s to 11 s (FPS) with the same scope and projected score. Every P0/P1 study path (B3 verbatim, status, B4 recovery, keybind commands) is deterministic and identical in both modes.

Limitations:
- There is one run per prompt per mode.
- The off-topic guard was added after round 1.
- R1's browser run and V1's review covered legacy on `2a617c2`, not this code.
- Semantic uses two calls on off-topic and explain turns, which were 5–15 s slower than legacy.

If the coordinator cannot repeat a short B1/B2 browser spot-check in semantic before the session, stay on legacy. Legacy is now also correct on every P0/P1 path and lost only the conversational paraphrase.

## Reproduction

The driver and runner are in the X1 scratchpad (`model_first_eval.py`, `run_eval.sh`). They take the lock, rsync `backend/` and `data/` into `/private/tmp/gameplan-x1-eval.*`, start `uvicorn app.main:app --port 20912` for each mode with the settings above, run the prompts through the study API (experimenter default overrides for B2/B3, a real A1 walkthrough for B1, a real B3 for B4), and write `legacy.json` and `semantic.json`. Raw outputs stay outside Git. Round 2: `/private/tmp/gameplan-x1-eval.jggOz5`, base `21cbf6e` plus the agent changes listed above.
