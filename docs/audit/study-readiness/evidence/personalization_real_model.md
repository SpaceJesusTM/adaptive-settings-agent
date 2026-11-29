# W2b cross-game personalization and Discover integration

## API contract

- `POST /api/games/{game}/relevant-now/stage` accepts `{cardId}` and returns the normal Proposal. Stage uses the server's held card and fresh eligibility checks.
- Relevant Now adds `activeCount`. Render cards with `state` equal to `suggested` or `changed`. The payload can retain recently resolved cards with their original IDs. Cross-game cards carry `triggerGroup: "cross_game"`, `canStage`, `collisionReason`, `transferEvidence`, and `uncertainty`.
- Mark checked accepts `{checkId: card.cardId}` for any inspect card. The existing onboarding check IDs also work.
- Proposal items add nullable `collisionReason`. Edit a colliding key to a free key or resolve its existing binding in Settings before Apply. The server repeats collision validation inside Apply and returns 409 `keybind_collision` on conflict. Reject suppresses a Discover-origin card. Use `reason: "unstage"` to return it to Discover.
- History adds `entryType`, `appliedCount`, `originalProposalCount`, and optional `discoverCard`. For `entryType: "discover_inspection"`, `discoverCard` includes the original snapshot and `liveValue` / `liveDisplay`. Revisit navigates to `discoverCard.settingId` in the entry's `game`. Applied Discover entries remain ordinary `change_batch` records with one Undo action and the source label “Applied from Discover.”
- Profile adds `observed.crossGameEvidence`. Chat adds `crossGameOpportunities` to transfer results. An opportunity conveys the corresponding source and target observations, candidate value/display, eligibility and conflict reason.

## Reproduction and fix

The original comparison matched control keywords and selected at most three curated topic records. The walkthrough's broad request matched no topic, so the tool could succeed while returning no comparison. The goal planner independently needed an optimization objective or saved priorities to make a candidate eligible. Its prompt only rendered the comparison records. None of these steps supplied the model with the actual source-game manual edits in that broad turn. The focused sensitivity question hit the existing topic mapping and conversion.

The transfer path reads the current source and target configurations with event provenance. A bounded model call ranks eligible settings by index. The server supplies the values and explanations and independently checks eligibility before staging. Discover uses the same opportunities with deterministic ranking and performs no inference calls. Consecutive edits that return to the starting value contribute zero positive transfer evidence. Saved priorities and settings observations use separate fields.

## Gemma rehearsal

Each row used a fresh temporary workspace with 17 synthetic developer edits across 14 VALORANT controls. The rehearsal used the Ollama lock and the installed `gemma4:12b-it-q4_K_M` model. Each turn completed one structured model selection. Recorded timings are end-to-end turn latency on the local machine.

| Prompt | Time | Eligible | Staged | Outcome |
| --- | ---: | ---: | ---: | --- |
| Based on how I configured VALORANT, help me configure CS2 to suit my preferences. | 15.459 s | 6 | 4 | Disabled V-Sync, 1.27 sensitivity, 2× MSAA and Medium Model / Texture Detail. |
| Use my VALORANT setup as a starting point for tuning CS2. | 19.653 s | 6 | 4 | Same four draft values. |
| Adapt my settings for CS2 using the choices I made in VALORANT. | 6.487 s | 0 | 0 | Initial direction heuristic incorrectly treated CS2 as the source. |
| Same second paraphrase after direction fix | 16.549 s | 6 | 4 | Disabled V-Sync, 1.27 sensitivity, 2× MSAA and Low Shader Detail. |
| What was my mouse sensitivity in VALORANT, and what should I set it to in CS2? | 15.725 s | 1 | 0 | Reported VALORANT 0.400, CS2 current 1.25 and suggested 1.27, with equal DPI, default yaw, FOV and ADS caveats. |

All five runs preserved the initial committed CS2 state. The successful broad replies reported the Buy Menu collision and the CS2 positional-audio inspection. The chat response uses the bounded selection for ranking and the validated mapping for the stated evidence and rationale. The tests cover editing a colliding draft to a free key and applying it without moving Buy Menu.

## Design basis

- ReLay and Alves et al. motivate distinguishing exploratory and net manual edits from confirmed setup facts. Coherent same-session choices receive a small tentative score adjustment. This rehearsal does not establish stable preferences.
- MAESTRO and Just-In-Time Objectives inform the priority and protection checks. A retained current choice can produce an inspection rather than a conflicting proposal.
- Findlater and McGrenere and Todi et al. inform the cap, evidence-sensitive ranking, and canonical navigation for inspections. Utility and participant comprehension have not been measured.
- Cocoa and DuetUI inform editable review with explicit application. Validated catalogue controls and transaction checks define the simulator boundary.

### Final broad rerun

Three further real turns repeated the broad prompts after the ranking and provenance changes. In prompt order, the runs took **14.491 s**, **14.791 s**, and **23.391 s**. Each found six eligible mappings, staged four, and preserved all committed CS2 settings. Gemma ranked V-Sync, mouse sensitivity, MSAA, and Shader Detail first for all three. Medium Model / Texture Detail remained an eligible comparison. The focused read-only path now returns the measured deterministic yaw calculation directly when there are no candidates to rank.
