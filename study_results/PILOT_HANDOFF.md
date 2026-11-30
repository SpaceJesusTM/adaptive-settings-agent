# GamePlan Windows pilot handoff — 2026-11-29

All evidence below is from this Windows desktop unless marked "Mac".

## 1. Frozen configuration
- Repo: `E:\VS Code Projects\LocalAgenticAI\FINAL_PILOT_STUDY`
- Branch `feat/windows-pilot-readiness` (pushed), commit `8c00d77fb8036093f3fbd6e667e1b46bd959a880`. Based on `1adcd39` (preserved unchanged on `feat/final-study-acceptance`).
  - `8bb758e` Windows launchers + test-fixture fixes (tests only)
  - `9a1cb77` `OLLAMA_KEEP_ALIVE` setting (default 15m; pilot 2h)
  - `86cfa19` export verifier scoped to the selected study (verifier only)
  - `8f1526c` warm script uses `OLLAMA_KEEP_ALIVE`
  - `8c00d77` per-study `STUDY_TIME_CAPS`; pilot uses `disabled`. No enforced time limits, no countdown or limit text, and `timed_out` cannot occur. The export manifest records `timeCapsEnforced: false`.
  - No change to protocol file, task text, rubric or scoring. Caps are no longer enforced (researcher-managed timing).
- `.env`: `OLLAMA_MODEL=gemma4:12b-it-q4_K_M`, `AGENT_REASONING_MODE=legacy`, `AGENT_DISCOVERY_POLICY=current`, `OLLAMA_KEEP_ALIVE=2h`, `STUDY_TIME_CAPS=disabled`, `OLLAMA_THINK=false`, `OLLAMA_NUM_CTX=8192`, `AGENT_FAST_PATH=true`, `BACKEND_HOST=127.0.0.1`, `BACKEND_PORT=20865`, `CSC2524_DB_PATH=data/local/pilot/gameplan.db`.
- Ollama 0.40.19 at 127.0.0.1:11434. The export manifest records commit, modelTag, reasoning mode, Discover policy and dataKind.

## 2. Start / stop
- URL: http://127.0.0.1:20865/
- Start: double-click `Start GamePlan.cmd` in the repo root. It builds the frontend (~5 s), starts the server in that console and opens the browser. It prints URL, model, mode and DB path. If GamePlan is already running, it only opens the browser.
- Stop: Ctrl+C in that console, or double-click `Stop GamePlan.cmd`. After Stop, the console may print "A process exited unexpectedly"; this is harmless.
- Warm: double-click `Warm Model.cmd`. It should report `keep_alive 2h`, and `ollama ps` should show `100% GPU ... 2 hours from now`.
- Do NOT accept or restart an Ollama update before or during the session. An interrupted auto-update caused the earlier CUDA crash. Don't run other models or games on the GPU. Keep the PC from sleeping.
- Current state: GamePlan is running in its console window and the model is warm (2 h). Re-run Warm Model if more than 2 h pass before P01.

## 3. Reasoning mode: legacy (frozen)
Bounded check with real Gemma on Windows:
- Semantic: B1, B2 (7/8 after Apply, protected settings kept), B3 protocol text 4/4, B4 restore 40→80 (80→60→40 chain), explanation and status all passed. It failed a natural B3 paraphrase (2/4).
- Head-to-head on 5 natural B3 paraphrases plus the protocol text: semantic staged 8/18 correct targets, legacy 11/18. Both 3/3 on the protocol text.
- Neither mode wrote settings without Apply. There were 0 fallbacks.

Legacy was equal or better everywhere and has the broader browser verification, so it is frozen. Do not switch during the study.

Desktop latency (warm, Windows), legacy:
| Turn | Latency |
|---|---|
| B1 transfer | 4–5 s |
| B2 mixed | 7.4 s |
| B2 extreme FPS | 9.5 s |
| B3 paraphrases | 3.4–4.4 s |
| B3/B4 exact (deterministic rules path) | <0.2 s |

Expect participants to complete some natural-language B3 items manually; the assistant re-asks for items it did not bind. This is a genuine AI limitation and is scored faithfully on committed values.

## 4. Running P01
1. Experimenter → choose a real participant session (not Simulated rehearsal), ID `P01` → Create participant → **Open participant tasks**. This link switches Experimenter off.
2. Pre-A Free Exploration demo: **Open Free Exploration** → VALORANT. Free Exploration defaults to baseline: no Chat, Discover or History. Optionally confirm via Experimenter → **A · Static baseline** highlighted → Experimenter off. Return with **Back to study tasks**.
3. Each task: **Prepare** → instructions plus **Start task** appear; the timer is not running → read the script text (identical on screen) → **Start task** → observe → on declared completion **I'm done → Confirm finish** (no automatic time-out; to end a task yourself, use Experimenter's stop/abandon control) → **Back to study tasks**. The next task is offered.
4. Headings differ from the script but the instructions match verbatim. No time limits are shown:

| Script | On screen |
|---|---|
| A2 Graphics quality | Graphics for casual play |
| A3/B3 Exact settings | Specific settings |
| A4/B4 Recovery | Volume recovery |
| B1 Personal setup and transfer | Personal setup |
| B2 Competitive graphics | Graphics for competitive play |

5. A4/B4 targets are the volume immediately before A3/B3 (fixture 80%), not the A1 value. If A3/B3 had no net volume change: task list → Experimenter → select A4/B4 under **Task** → enter **Setup or retry reason** → **Mark task unavailable** → wait for "Task marked unavailable." → Experimenter off. This is exported as unscored with an intervention; no success is fabricated.
6. A retry creates a new attempt and keeps the old one. Script edits needed: drop "Each task has a time limit" and "At the cap, let the app time out".
7. Discover is not accessible after B1 Finish. Use the script's "record not observed" branch. Discover activity during B1 is in the export.

## 5. Independent navigation probe (after each block, 60 s, manual stopwatch)
- Enter: task list → **Open Free Exploration** → top bar **VALORANT** or **CS2**. Assistance stays hidden; if in doubt, Experimenter → **A · Static baseline** → Experimenter off. Reload the page to clear search highlights. Neutral start: VALORANT **General** tab; CS2 **Video → Video**, scrolled to top. Search is available.
- Exit: **Back to study tasks**. Free Exploration is a separate database. It does not affect scored attempts or B1's A1 evidence (verified).
- Targets (researcher only):

| Game | Target | Location |
|---|---|---|
| VALORANT | Packet Loss | Video → Stats → Performance Stats |
| VALORANT | Total Frame Time | Video → Stats → Performance Stats |
| VALORANT | Client FPS | Video → Stats → Performance Stats |
| CS2 | Show network problems (ticks missed due to loss / jitter) | Game → Telemetry |
| CS2 | Show frame time and FPS | Game → Telemetry |
| CS2 | Buffering to smooth over packet loss / jitter | Game → Game |

- Recognition key (researcher only). In both banks, the present items are list positions 2, 3, 5 and 7:

| Game | Present | Absent |
|---|---|---|
| VALORANT | Instability Indicators, VOIP Ducks Music, Game to Render Latency, First Person Handedness | Auto-adjust Minimap Contrast, Adaptive Footstep Equalizer, Crosshair Motion Smoothing, Automatic Network Region Switching |
| CS2 | Streamlined Push To Talk, Show Team ID Through Walls, Perspective Correction, Predict Kill Ragdolls | Dynamic Footstep Amplification, Adaptive Radar Contrast, Automatic Network Region Switching, Automatic Crosshair Motion Smoothing |

## 6. Recording and measures
- Automatic (export): per-attempt start/finish/elapsedMs/status/attemptId; initial and final snapshots; A2/B2 /8, A3/B3 /4, A4/B4 recovery with method and actor; protected-setting violations; change ledger; navigation and search events; chat messages; AI run route, source and latency; AI-pending intervals; proposal ledger (proposed/edited/rejected/applied); Discover events; experimenter notes and interventions.
- Manual (Study Run of Play / worksheet): background, pre/post comprehension, recognition, the navigation probe (time and success), NASA Raw TLX, C1–C6 and B1–B5 ratings, preference reasons, Discover noticed/prompted, observed AI-only waiting, interview. Join by study ID + task ID + attempt ID (shown in Experimenter → Study controls → attempt detail).
- In-app notes: Experimenter → Study controls → **View attempt detail and scores** → note with its type (use `intervention` for any hint) → **Save note** → switch back to participant view. Verified: participant event counts unchanged (6→6) and committed values unchanged.

## 7. Export and storage
- Storage: `data\local\pilot\gameplan.db` and `data\local\pilot\studies\` (registry `study.db` plus per-attempt DBs). Git-ignored.
- Export: Experimenter → Study controls → **Download complete JSON** (`gameplan-P01.json`), then **CSV table** → Attempts / Events / Scores / Proposal ledger → **Download CSV** for each. Files go to Downloads.
- Verify:
  ```
  cd "E:\VS Code Projects\LocalAgenticAI\FINAL_PILOT_STUDY"
  .venv\Scripts\python.exe scripts\verify_study_export.py "$env:USERPROFILE\Downloads\gameplan-P01.json" data\local\pilot --source .
  ```
  Exit 0 means the export is reconstructed and matches.
- Backup: stop GamePlan, copy `data\local\pilot` and the downloads to private storage outside Git.

## 8. Measurement evidence (Windows)
- Timing (independent clock, Python `time.time()` plus a PowerShell UtcNow cross-check):
  - A1 independent 45.003014 s vs exported 45.003 s (start +8.6 ms, finish +8.5 ms).
  - B1 2.004 s vs 2.026 s.
  - Preparation (10.2 s) excluded.
  - Deadline and Start unchanged after re-fetch and browser reload.
  - AI-pending intervals inside elapsed time.
  - Cap, timer re-arm after restart, late-AI cancellation, and timed_out/abandoned/completed distinction covered by passing pytest clock tests.
- Restart: export byte-identical before and after a server restart (excluding exportedAt).
- Scoring: independent recomputation from snapshots matched every exported score.
  - A2 and B2 2→8/8; A3 and B3 0→4/4; A4 and B4 1/1.
  - Recovery restored the pre-A3/B3 value after multi-step chains (80→60→40→60 and 80→60→40).
  - A3/B3 scores frozen after recovery. Staged-only values not scored. Protected-setting violations detected.
- Verifier: 0 errors on the scripted rehearsal, the full API rehearsal, and the real-Gemma rehearsals.
- Suites: backend 349 passed / 1 skipped; vitest 72; build OK; Edge e2e 28/28 (Mac reported 29).

## 9. Limitations
- Natural-language B3 requests are only partly handled by the assistant in either mode.
- No full natural human-paced browser rehearsal of all 8 tasks was run on Windows. The facilitator workflow was checked in Edge (headless) for A1, A2-next, A4/B4 unavailable, B1, B3 HUD Done and B4 History, with the rest via API and tests.
- The Ollama keep-alive change postdates the semantic run; it affects residency only.
- Actual Claude/Codex usage remaining could not be inspected from here.

## Uncapped-mode verification (Windows, 8c00d77)
- A4: 95.187 s by independent clock vs 95.183 s exported. B4: 80.192 s vs 80.192 s. Both old caps were 60 s.
- After the old cap, re-fetch and Edge reload kept the task active with no countdown, and a setting change, chat and Apply were accepted.
- Verifier exit 0; independent scores matched.
- Tests: backend 356/1 skip, vitest 73, build OK, e2e 28.
- Pilot config check: manifest `timeCapsEnforced: false`, `deadlineAt: null`.
- REHEARSAL01 (the user's 17:43 run) archived to `data/local/rehearsal/user-REHEARSAL01-20261129`; pilot storage fresh.
