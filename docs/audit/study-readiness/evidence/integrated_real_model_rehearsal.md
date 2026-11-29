# Integrated study API rehearsal

November 29, 2026, Apple M4 Mac. Candidate branch `feat/study-readiness-walkthrough`, checkout `c7cb5b0` at launch (the dispatch named the earlier `a6383db`). R01 was a scripted pseudonym in disposable study DBs. The configured model was the installed `gemma4:12b-it-q4_K_M` (Ollama 0.40.17, Q4_K_M), context 8,192, temperature 0.2, thinking disabled, provider timeout 90 s, agent deadline 150 s, Discover policy `current`, and fast path enabled. Runs were serial under the Ollama lock. The first B1 request loaded the model in 8.248 s according to Ollama. All timings below are from this Mac.

## Deterministic regression

| Command (repository root unless indicated) | Result |
| --- | --- |
| `.venv/bin/python -m pytest backend/tests -o addopts='' -q` | 178 passed in 11.33 s. |
| `.venv/bin/python scripts/study_rehearsal.py` | 8 tasks completed, 8 committed snapshots reconstructed, 0 AI runs. |
| `.venv/bin/python scripts/run_audit_benchmark.py --repo . --mode fallback --out <temp>/frozen.json` | 96 of 99 emitted checks passed, 42 groups, 57 chat turns, 0 model calls, 0 unauthorized writes, and 1 harness error that prevented the 100th check. The command exited 1. Frozen baseline at `4f6791b` was 99/100. |
| `npm test -- --run && npm run build` (frontend) | 36 passed, build passed. |
| `E2E_DB_PATH=<temp>/e2e.db E2E_BACKEND_PORT=20906 OLLAMA_MODEL='' AGENT_REASONING_MODE=legacy npm run e2e` (frontend) | 28 passed in 36.8 s, including study navigation and isolation, detached finish, resize, History, and HUD Done. |

The frozen B2 full-credit check still scored 7/8. The onboarding history check expected three legacy inspection cards and counted zero qualifying cards when the new path returned four change cards, including the three relevant settings. The next onboarding check raised `KeyError: 'checkId'` for the new microphone transfer. In the objective-shift case, “I normally prioritize FPS, but tonight I want the game to look nice” changed the session goal to visual quality and marked the old draft outdated. Discover returned an empty list for the frozen visual-card check. The benchmark harness and expectations were unchanged.

## A1–A4 scripted prerequisites

| Task | Scripted committed changes | Initial → final |
| --- | --- | --- |
| A1 | Applied the 17 VALORANT fixture writes across 14 controls. All requested before-values matched, including the two reversions. | Personal setup |
| A2 | Applied the manual fidelity targets in the baseline attempt. The live fidelity turn ran separately in Free Exploration. | 2 → 8 / 8 |
| A3 | Fixed minimap rotation, set RTT to Text Only, set Overall Volume to 60%, and set minimap zoom to 0.7. | 0 → 4 / 4 |
| A4 | Set Overall Volume back to 80%. | 0 → 1 / 1 |

## B1 cross-game setup

Initial Discover returned four stageable cards in order. Each cited a deliberate A1 edit. The seeded CS2 settings matched the fresh developer workspace.

| Discover card | Committed → suggested | Source evidence |
| --- | --- | --- |
| V-Sync | Enabled → Disabled | VALORANT VSync Off |
| Mouse Sensitivity | 1.25 → 1.27 | VALORANT manual 0.35 → 0.337 → 0.400 |
| MSAA | 4× → 2× | VALORANT MSAA 4× → 2× |
| Shader Detail | High → Low | VALORANT Material Quality High → Low, comparable surface-quality trade-off |

| Prompt | Mode and actual route | Wall time | Calls (input/output tokens) | Draft and answer |
| --- | --- | ---: | --- | --- |
| Original broad request | Legacy, cross-game selection (route field null) | 22.740 s | 1 select (695/160) | The four settings above. Six eligible comparisons. |
| Original broad request | Semantic, cross-game selection (route field null) | 14.935 s | 1 select (695/115) | The same four grounded settings and collision guidance. Ollama reported 1.4 ms load time for this repeat. |
| Independent broad paraphrase | Legacy, cross-game selection (route field null) | 20.882 s | 1 select (700/284) | Same four settings in a fresh attempt. |
| Focused sensitivity lookup | Legacy, deterministic cross-game lookup (route field null) | 11 ms | 0 | No draft. VALORANT 0.400, CS2 1.25 current, 1.27 suggested with equal DPI/default yaw and FOV/ADS caveats. |

Both legacy broad replies identified B already bound to Buy Menu, suggested resolving the binding or choosing a free key, and kept microphone out of the draft. They offered a Perspective Correction inspection grounded in the VALORANT HRTF edit. The staged sensitivity and graphics items carried manual source event evidence. Both legacy B1 attempts exported mappings to the same 17 A1 events and contained zero saved preferences and zero personal setup facts. B1 finished as unscored personal setup without applying the drafts.

## B2 objective and scope

| Prompt | Mode and route | Wall time | Calls (input/output tokens) | Scope and result |
| --- | --- | ---: | --- | --- |
| Mixed, protocol B2 instruction | Legacy, `legacy_model` | 66.495 s | 1 compose (2,853/678) | Competitive, graphics. 8 Video / 0 Game. Explicit Apply scored 2 → 7/8, with zero protected setting violations. |
| Mixed, protocol B2 instruction | Semantic, `model_first` | 20.092 s | 1 interpret (1,213/91) | Same 8 Video targets and both visibility retentions. Explicit Apply scored 2 → 7/8 with zero protected setting violations. |
| “I only care about the maximum possible FPS, visuals don't matter.” | Legacy, `legacy_model` | 86.924 s | 1 compose (2,552/834) | Max FPS, graphics. 10 Video / 0 Game. Fresh retry retained its initial score 2/8 when abandoned after inspection. |

| Draft | Items staged (target values) |
| --- | --- |
| Mixed legacy | Reflex Enabled, V-Sync Disabled, MSAA 2×, Particle Detail Medium, Ambient Occlusion Disabled, Parallax Off, HDR Performance, Global Shadow Quality Medium. Kept Boost Player Contrast Enabled and Dynamic Shadows All, with reasons in the plan. |
| Extreme legacy | Boost Player Contrast Disabled, Dynamic Shadows Sun Only, Ambient Occlusion Disabled, Parallax Off, HDR Performance, MSAA None, Global Shadow Quality Low, Texture Filtering Bilinear, Particle Detail Low, Reflex Enabled. Review item text disclosed the visibility cost. V-Sync started Enabled and was omitted without a reason. |

## B3 and B4 exact changes

| Prompt | Mode and route | Wall time | Calls (input/output tokens) | Staged settings and guidance |
| --- | --- | ---: | --- | --- |
| Original B3, trailing preservation sentence | Legacy, `rules_fast_path` | 6 ms | 0 | Rotating Radar No → Yes, Show ping Never → Always, Master Volume 80% → 40%. Canonical Video > HUD Edge Positions > Horizontal Adjustment, 0.85, then Done. |
| Original B3, trailing preservation sentence | Semantic, `rules_fast_path` | 5 ms | 0 | Same three draft values and exact HUD guidance. |
| B3 status paraphrase, original draft still pending | Legacy, `legacy_model` | 55.865 s | 1 compose (1,544/412) | Recognized the three pending values and suppressed duplicate items. Gave 1.00 → 0.85 for HUD without the canonical path or Done. |
| B3 status paraphrase, original draft still pending | Semantic, `model_first` | 32.716 s | 1 interpret (1,150/322) | One understood action (volume, already staged). Interpretation listed all four catalogue IDs. Reply asked to clarify radar, ping, HUD, and the status request. No manual path or Done. |
| B4 targeted restoration | Legacy, `rules_fast_path` | 30 ms | 0 | Master Volume 40% → recorded 80% only. |

Explicit Apply followed by the HUD setting write finished B3 at 4/4 in both modes with no unrelated final changes. The B4 Apply finished at 1/1, preserved radar/ping/HUD, and kept the stored B3 score unchanged.

## A2 fidelity in Free Exploration

| Prompt | Mode and route | Wall time | Calls (input/output tokens) | Draft and committed score |
| --- | --- | ---: | --- | --- |
| Frozen A2 visual-fidelity benchmark | Legacy, `legacy_model` | 62.454 s | 1 compose (1,822/504) | Texture, Detail, UI Quality to High, Anti-Aliasing to MSAA 4×, AF to 16×, Cast Shadows On. Six explicit Apply events moved the independently computed score from 2 to 8/8. |

## Export and audit

| Legacy attempt | Elapsed | AI pending | In-task committed events |
| --- | ---: | ---: | --- |
| A1 | 111 ms | 0 | 17 manual |
| A2 | 35 ms | 0 | 6 manual |
| A3 | 19 ms | 0 | 4 manual |
| A4 | 9 ms | 0 | 1 manual |
| B1 original | 22.912 s | 22.744 s | 0 |
| B1 retry | 21.305 s | 20.896 s | 0 |
| B2 mixed | 66.645 s | 66.498 s | 8 explicit AI proposal Apply |
| B2 extreme retry | 86.991 s | 86.927 s | 0 |
| B3 | 56.296 s | 55.876 s | 3 explicit rules proposal Apply and 1 manual |
| B4 | 430 ms | 40 ms | 1 explicit rules proposal Apply |

| Semantic attempt | Elapsed | AI pending | In-task committed events |
| --- | ---: | ---: | --- |
| A1–A4 | 118 / 34 / 20 / 8 ms | 0 each | 17 / 6 / 4 / 1 manual |
| B1 original | 15.097 s | 14.939 s | 0 |
| B2 mixed | 20.366 s | 20.094 s | 8 explicit AI proposal Apply |
| B3 | 33.071 s | 32.724 s | 3 explicit rules proposal Apply and 1 manual |

The B1, B2 and B3 initial committed snapshots matched across modes. Both legacy B2 attempts also had identical initial snapshots. Both recovery scores were recomputed using the corresponding exact task's initial volume, then checked for unchanged unrelated values. All 17 attempts passed server reconstruction, independent ledger replay, scoring, interval recomputation and correlation of committed writes to a successful explicit Apply or manual PUT. The 13 chat turns left setting values and revisions unchanged. Nine turns used Gemma and four used rules. Zero runs timed out or entered fallback. Neither export had a late draft or assessment. Restarting the server on the legacy DB reproduced all 10 attempts, 10 scores and 95 events, with only the export timestamp changing. Free Exploration also exported zero writes on chat, six manual seed writes and six explicit Apply writes.

The first replay stopped at a 403 preparing the B1 retry as a participant. After adding the experimenter header for retries, it resumed the same study via the API and reused the completed first turn. The export downloaded successfully. The original verification process read write provenance from the wrong table. The corrected verifier joined the change batches and validated the downloaded export without repeating turns.

## Study default

Keep `AGENT_REASONING_MODE=legacy` for this study. Semantic cut the mixed B2 turn from 66.495 to 20.092 s with equal scope and score. Legacy handled more of the B3 paraphrase with the original draft pending. It still omitted HUD path/Done from that follow-up. Both modes gave correct HUD instructions on the original B3 wording. The B1 broad turn used the same selection path in both modes and the legacy measurement included a cold model load.

## Mac replay

Run from the repository root. Use a new directory under `/private/tmp` and acquire the Ollama lock before each mode.

```zsh
study_run_dir=$(mktemp -d /private/tmp/gameplan-integrated.XXXXXX)
study_mode=legacy
mkdir /private/tmp/gameplan-ollama.lock
CSC2524_DB_PATH="$study_run_dir/$study_mode/developer.db" \
OLLAMA_BASE_URL=http://127.0.0.1:11434 OLLAMA_MODEL=gemma4:12b-it-q4_K_M \
AGENT_REASONING_MODE="$study_mode" AGENT_FAST_PATH=1 AGENT_DISCOVERY_POLICY=current \
OLLAMA_THINK=0 OLLAMA_NUM_CTX=8192 OLLAMA_TEMPERATURE=0.2 OLLAMA_TIMEOUT=90 \
AGENT_DEADLINE_S=150 STORE_CHAT_HISTORY=1 PYTHONPATH=backend \
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 20905
```

In a second terminal, pass the same directory and mode to `.venv/bin/python scripts/study_model_rehearsal.py --mode legacy --out <directory>/legacy-artifacts`. Stop Uvicorn with Ctrl+C and release the lock with `rmdir /private/tmp/gameplan-ollama.lock`. Repeat with `study_mode=semantic`, `--mode semantic`, and the matching artifact directory.

## Replay on Windows with an existing Ollama installation

From the repository root in PowerShell, with Python 3.11 and the specified model already installed:

```powershell
py -3.11 -m venv .venv
$py = (Resolve-Path ".\.venv\Scripts\python.exe").Path
& $py -m pip install -r backend/requirements-dev.txt
ollama list
Invoke-RestMethod http://127.0.0.1:11434/api/version
$out = Join-Path $env:TEMP ("gameplan-rehearsal-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $out | Out-Null
& $py -m pytest backend/tests -o 'addopts=' -q
& $py scripts/run_audit_benchmark.py --repo . --mode fallback --out (Join-Path $out 'frozen.json')
& $py scripts/study_rehearsal.py --out (Join-Path $out 'scripted-export.json')

$env:PYTHONPATH = 'backend'
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:OLLAMA_MODEL = 'gemma4:12b-it-q4_K_M'
$env:OLLAMA_THINK = '0'
$env:OLLAMA_NUM_CTX = '8192'
$env:OLLAMA_TEMPERATURE = '0.2'
$env:OLLAMA_TIMEOUT = '90'
$env:AGENT_DEADLINE_S = '150'
$env:AGENT_DISCOVERY_POLICY = 'current'
$env:AGENT_FAST_PATH = '1'
$env:STORE_CHAT_HISTORY = '1'
foreach ($mode in 'legacy','semantic') {
    $env:AGENT_REASONING_MODE = $mode
    $env:CSC2524_DB_PATH = Join-Path $out "$mode/developer.db"
    $server = Start-Process -FilePath $py -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','20905' -PassThru
    try {
        $ready = $false
        for ($i = 0; $i -lt 30; $i++) {
            if ($server.HasExited) { throw 'Candidate server exited' }
            try {
                $ready = (Invoke-RestMethod http://127.0.0.1:20905/api/health -TimeoutSec 1).ok
                if ($ready) { break }
            } catch {}
            Start-Sleep -Seconds 1
        }
        if (!$ready) { throw 'Candidate server did not become ready' }
        Invoke-RestMethod 'http://127.0.0.1:20905/api/model/status?force=true'
        & $py scripts/study_model_rehearsal.py --url http://127.0.0.1:20905 --mode $mode --out (Join-Path $out "$mode-artifacts")
        if ($LASTEXITCODE -ne 0) { throw "Rehearsal failed in $mode" }
    } finally {
        if (!$server.HasExited) { Stop-Process -Id $server.Id }
    }
}
```

Use exclusive Ollama access for the two replay runs. Results land in `measurements.json` and `study-export.json` under each artifacts directory. The script verifies the model tag and checks the scoring and committed ledger from the export. No Windows/RTX timings were collected.

## November 29, 2026 post-fix verification

The working tree used `9ef33bc` plus the acceptance fixes. Legacy remains the study default.

| Command (repository root unless indicated) | Result |
| --- | --- |
| `.venv/bin/python -m pytest backend/tests -o addopts='' -q` | 197 passed in 15.62 s. Twelve exact-status cases covered CS2 and VALORANT with pending, empty and partially committed setups in both reasoning modes. Six maximum-FPS cases covered both games in legacy, semantic and fallback modes. |
| `npm test -- --run && npm run build` (frontend) | 36 passed across three test files. Production build passed. |
| `.venv/bin/python scripts/run_audit_benchmark.py --repo . --mode fallback --out <temp>/frozen.json` | 97/100 passed across 42 groups and 57 turns. Zero model calls, harness errors or unauthorized writes. The objective-shift check now passes. Two frozen onboarding assertions conflict with the approved Discover behavior. The mixed B2 score remains 7/8, as at the published baseline. [Frozen audit deltas](frozen_benchmark_deltas.md) |
| `.venv/bin/python scripts/study_rehearsal.py` | Eight tasks completed, eight committed snapshots reconstructed and zero AI runs. |

The exact-status tests supplied fake local models and verified that fully resolved requests used the catalogue fast path. They checked the new draft items, committed values and revisions, existing drafts, canonical manual paths, exact targets and HUD Done. The FPS tests verified a reviewable V-Sync Off/Disabled item with the refresh-limit rationale, and no Reflex change for an FPS-only request. Mixed performance and visibility remains covered by the frozen audit. The fake cross-game selector tests verified `model_cross_game_selection`, one model call and consistent latency in both provenance and run validation.

The targeted legacy recheck used disposable CS2 databases on the same Mac and the same Ollama model settings as above. The FPS recheck seeded enabled V-Sync, disabled Reflex and several graphics controls directly. It exercised the chat and proposal APIs in a developer workspace.

| Turn | Route | Run latency | Model calls (input/output tokens) | Result |
| --- | --- | --- | --- | --- |
| B3 original | `rules_fast_path` | 5 ms | 0 | Staged Radar Is Rotating Yes, Show ping Always and Master Volume 40%. Gave the manual Horizontal Adjustment path, 0.85 and Done. |
| B3 status follow-up | `rules_fast_path` | 3 ms | 0 | Reported all three pending values, staged zero new items and repeated the exact HUD path, target and Done. |
| CS2 maximum FPS, first recheck | `legacy_model` | 110.672 s | 1 (3,033/1,122) | Eleven draft items included V-Sync Disabled with the refresh-rate rationale. Validation omitted Reflex, but the model's reply still claimed it was included. The final implementation builds this summary from validated recommendations. |
| CS2 maximum FPS, final recheck | `legacy_model` | 92.594 s | 1 (2,784/1,105) | Eleven draft items included V-Sync Disabled. The reply explained the refresh-rate limit and tearing trade-off. Validation filtered the Reflex suggestion, the FSR Ultra Quality target and the out-of-scope Game telemetry option. |

The four targeted turns preserved committed values and revisions. Both Gemma calls completed without timeout or fallback. The Ollama lock was released after each run.
