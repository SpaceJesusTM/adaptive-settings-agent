# GamePlan study-readiness handoff (Nov 29, 2026)

The candidate is branch `feat/study-readiness-walkthrough`, starting from `4f6791b`. The final SHA is in the last commit's message and on GitHub. Nothing has been merged into any other branch. Raw participant or walkthrough exports are not in Git.

## Run it (Mac)

```sh
cd "/Users/samuelruo/Desktop/U of T/Fall 2026/CSC2524/csc2524-prototype/adaptive-settings-agent"
git switch feat/study-readiness-walkthrough && git pull
.venv/bin/python scripts/dev.py --serve      # builds the frontend, serves on one port
# open http://127.0.0.1:20865/          stop: Ctrl+C in that terminal
```

- `.env` is machine-local and git-ignored. It sets `AGENT_REASONING_MODE=legacy`, `AGENT_DISCOVERY_POLICY=current`, `OLLAMA_MODEL=gemma4:12b-it-q4_K_M`, `BACKEND_PORT=20865` and `CSC2524_DB_PATH=data/local/candidate/gameplan.db`. The original is saved as `.env.backup-before-study-readiness`.
- Storage: the developer DB is `data/local/candidate/gameplan.db`. Each participant study lives under `data/local/candidate/studies/`: `study.db` holds the registry and events, and there is one SQLite file per attempt plus one for Free Exploration. Back up by copying that folder while the server is stopped.
- Check Ollama first with `curl -s http://127.0.0.1:11434/api/tags | grep gemma4:12b-it-q4_K_M`. The first chat turn loads the model, which takes about 8 s on the M4.
- Clean scripted rehearsal without a model: `.venv/bin/python scripts/study_rehearsal.py --out /tmp/rehearsal.json`. Real-model rehearsal: `scripts/study_model_rehearsal.py`; commands for Windows/RTX are in `evidence/integrated_real_model_rehearsal.md`. Desktop performance has not been verified.
- The walkthrough checkout (`../adaptive-settings-agent-walkthrough`, port 20765, DB `data/local/pilot-walkthrough/gameplan.db`) and `4f6791b` were not touched. To go back to the stable build, run that checkout, or `git switch audit/overnight-agent-intelligence` here and restore `.env.backup-before-study-readiness`.

## Running a session

1. Open the URL and click **Experimenter**. Enter the pseudonym under **Create participant** (e.g. `P01`), then click **Open participant tasks**. The URL becomes `/?study=<id>`, and reloading it resumes the session.
2. The participant sees Free Exploration and eight tasks with neutral names in fixed order, A1…B4. Condition labels, rubrics and scores are never shown. Each task goes **Prepare** (untimed setup) → instructions → **Start task** (timer starts) → **I'm done** → confirm. At the cap, the server finalizes the task as timed out. Finished tasks are locked, and any write to them is refused with 409.
3. Experimenter panel:
   - Retry with a reason. This creates a new attempt; old attempts stay intact.
   - Add a note, hint, intervention, interruption or prompted-Discover annotation.
   - **Mark task unavailable** (e.g. A4 when A3 never changed volume) or **Use documented default setup**.
   - View attempt details and scores.
   - Enter raw assessment responses.
   - **Download complete JSON** / CSV (attempts, events, scores).
4. Dependencies:
   - B1 receives only the completed A1 attempt's VALORANT values and manual history.
   - A2/B2 and A3/B3 copy the previous task's committed values, then seed the scored controls.
   - A4/B4 copy the exact-task values plus only the volume change events.
   - Free Exploration and other participants are separate DBs.
5. Assessments not built into the UI are covered by `RESEARCHER_WORKSHEET.md` and its join keys (`studyId`, `taskId`, `attemptId`).

## Item status (Nov 29 feedback items 1–12)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Resizable docked workspace | Implemented | `DockResize.tsx`: drag plus keyboard separator, size remembered. Covered by Vitest and Playwright. Not checked by eye. |
| 2 | Discover lifecycle + History | Implemented | Checked, applied and staged cards leave the active list. History keeps read-only inspection entries and applied Discover entries linked to the original batch, showing proposed vs applied counts. Frozen-benchmark deltas: see below. |
| 3 | Baseline History gating | Implemented | Hidden in participant baseline. The server refuses participant History/Undo/restage (409) but still logs them, and the experimenter can still use them. Verified in the browser by the coordinator. |
| 4 | Reconstructable logging, inspection as weak evidence | Implemented | `study_events`, an API audit middleware, batched UI events with deduplication, the export, replay validation and derived AI-pending time. Inspection counts as weak, non-preference evidence. |
| 5 | Cross-game personalization from actual behaviour | Implemented | One evidence view shared by Chat, Discover and System Understanding. B1 broad prompt and paraphrase gave 4 grounded staged suggestions with real Gemma. |
| 6 | Stageable personal-control transfers | Implemented | Hipfire sensitivity yaw conversion (0.400 → 1.27, with caveats). Keybinds check for collisions, and the B / Buy Menu conflict has to be resolved explicitly. |
| 7 | Broader cross-category ranking | Implemented | With the walkthrough history, initial B1 Discover showed V-Sync, sensitivity, MSAA and Shader Detail, each citing a deliberate A1 edit. |
| 8 | Concise explanations | Partial | The sensitivity answer was condensed to one canonical link plus expandable detail, and participant diagnostics are hidden. Other explanation types were not reworked one by one. |
| 9 | Objective intensity + semantic scope | Implemented | Post-fix: explicit max-FPS stages V-Sync off with a refresh-cap rationale (CS2 Gemma replay: 11 items, 92.6 s). B2 mixed scored 7/8 with no Game items. A2 fidelity scored 8/8. Extreme FPS behaves differently from mixed. Temporary goals are not saved as durable preferences. |
| 10 | Exact instructions + recovery | Implemented | Post-fix: a status follow-up reports committed, pending, newly staged and manual values (HUD path, 0.85, **Done**) without duplicate proposals. B3 original prompt scored 4/4 in both modes (rules, 5–6 ms). B4 restored only volume, scored 1/1, and left the B3 score intact. |
| 11 | Local-model-first interpretation | Partial | An opt-in `semantic` route with structured interpretation and labelled provenance. It is faster on long objectives (B2 20 s vs 66 s) but asked again for already-supplied values in a B3 follow-up. The study default stays `legacy`, which still uses the rules fast path for exact commands. |
| 12 | Structured study mode | Implemented | Landing page, 8 versioned tasks, attempts, server timing and caps, idempotent Start/Finish across windows, isolation, scoring, complete JSON/CSV export, protocol addendum. |

## Verified test evidence (measured)

Coordinator re-ran these after the final fixes:
- Backend: `.venv/bin/python -m pytest backend/tests -q -o addopts=''`, **197 passed** (125 at `4f6791b`).
- Frontend unit: **36 passed** (28 at `4f6791b`). Build passes.
- Playwright (W3, temp DB): **29 passed**; W4's later re-run passed 28 journeys.
- Frozen audit: `.venv/bin/python scripts/run_audit_benchmark.py --repo . --mode fallback --out <tmp>/frozen.json`, **97/100** with 0 harness errors and 0 unauthorized writes (99/100 at `4f6791b`). Of the three failures, two are approved §6.2 behaviour changes: the A1→B1 microphone/ping transfers are now stageable changes rather than inspection cards. The third is the baseline B2 mixed check, 7/8, which also failed at `4f6791b`. No frozen assertion was edited; see `evidence/frozen_benchmark_deltas.md`.
- Scripted study rehearsal: `scripts/study_rehearsal.py`, **8/8 tasks, 8/8 snapshots reconstructed**.

Real-model rehearsal: Mac M4, `gemma4:12b-it-q4_K_M`, serial runs, 13 turns, zero timeouts, zero chat-time committed writes. B1 broad: 22.7 s legacy (cold). B2 mixed: 66.5 s legacy vs 20.1 s semantic. B2 extreme: 86.9 s. A2 fidelity: 62.5 s. B3 original: ~6 ms (rules). B4: 30 ms (rules). Details: `evidence/integrated_real_model_rehearsal.md`. These are simulator rehearsals, not human results.

## Known limitations and changed assumptions

- The private walkthrough export was not used (a macOS permission prompt on `~/Downloads`). B1 was validated against a synthetic reconstruction of brief §6.1 (`backend/tests/fixtures/personalization/walkthrough.json`).
- Cross-game mappings are curated; any setting pair not on the list has no mapping. A seeded value equal to the catalogue default counts as "never changed".
- The protocol changes: baseline History/Undo are now hidden from participants, and A3/B3 and A4/B4 inherit values from the previous task. The Google Doc edits needed are listed in `PROTOCOL_ADDENDUM.md` § Google Doc updates. The Google Doc itself was not modified.
- The assessment UI is a raw-entry form. The structured instruments are in `RESEARCHER_WORKSHEET.md`.
- HUD Done and Video Apply were covered by Playwright and backend guidance. The real-model B3 run used a direct setting write for the HUD change.
- The study protocol still needs consent and course approval. No human data was collected or invented.

## Afternoon review checklist

1. B1: finish A1 with your own edits, then in B1 open Discover and send the broad VALORANT→CS2 request. Check the cards, the conflict on B, the staged sensitivity, and that nothing applies before you press Apply.
2. B3/B4: paste the B3 prompt, apply it, set HUD 0.85 + Done, finish. Then do B4 restore, apply, finish. Check the scores in the experimenter detail view.
3. Run one full P0x lifecycle and download the JSON. Confirm `validation` passes and the events match what you did.
4. Baseline tasks A2–A4: no assistant or History, instructions visible, timer, lock after finish.
5. Resize, pop out and dock, Discover checked/applied removal, History revisit.
6. Freeze only after a personal rehearsal and consent/course approval.
