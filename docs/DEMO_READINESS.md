# GamePlan demo readiness

Use **feat/cross-platform-demo-readiness** from the **adaptive-settings-agent-demo** checkout. It starts from the Windows results commit **268f5c9** and uses the application evaluated at **8c00d77**. Backend and frontend runtime code, catalogues, protocol and scoring files match the evaluated build. The demo configuration also matches its inference settings.

## Mac start, warm and stop

```sh
cd "/Users/samuelruo/Desktop/U of T/Fall 2026/CSC2524/csc2524-prototype/adaptive-settings-agent-demo"
open -a Ollama
.venv/bin/python scripts/smoke_check.py --real-model
.venv/bin/python scripts/dev.py --serve
```

Open [GamePlan's developer simulator](http://127.0.0.1:20875/?mode=developer). This route uses the regular simulator and needs no study ID. Press **Ctrl+C** in the launch terminal to stop GamePlan. To refresh the warm model from another terminal while GamePlan is running, use `.venv/bin/python scripts/smoke_check.py --backend --real-model`. `ollama ps` shows residency. The diagnostics use a tiny temperature-zero request and the configured keep-alive and context.

The isolated Python environment and frontend packages are installed. To reproduce them in a fresh checkout, run `python3.11 -m venv .venv`, `.venv/bin/python -m pip install -r backend/requirements-dev.txt`, and `npm --prefix frontend ci`. Copy `.env.example` to `.env` in a fresh checkout and apply these values.

```dotenv
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=gemma4:12b-it-q4_K_M
AGENT_REASONING_MODE=legacy
AGENT_DISCOVERY_POLICY=current
AGENT_FAST_PATH=true
OLLAMA_KEEP_ALIVE=2h
STUDY_TIME_CAPS=disabled
OLLAMA_THINK=false
OLLAMA_NUM_CTX=8192
BACKEND_HOST=127.0.0.1
BACKEND_PORT=20875
FRONTEND_PORT=16875
CSC2524_DB_PATH=data/local/demo/gameplan.db
```

The demo starts from the default synthetic scenario in VALORANT. Turn on **Experimenter** if the controls are hidden. Make your manual VALORANT edits, then choose **CS2** and **B · Adaptive** in the same session. Open **Workspace → Discover** before sending chat if you want to show evidence from those edits. **My Priorities**, **Pinned**, **Changes**, and **History** are available in adaptive mode. The simulator settings are local.

To reset the demo while it is running, use **Experimenter → Study controls → Study start: VALORANT regular, CS2 newcomer → Full reset → Confirm reset**. Preserve the same session between VALORANT and CS2 for the cross-game demonstration. With the server stopped, use `.venv/bin/python scripts/reset_demo.py --scenario default`. This targets the configured demo database and writes a backup under **data/local/demo/backups/**.

## Windows

The evaluated Windows batch and PowerShell launchers are preserved. With the Windows project environment installed and its local configuration set, **Start GamePlan.cmd** launches the app, **Warm Model.cmd** loads the exact configured tag for two hours, and **Stop GamePlan.cmd** stops the configured server. Use a separate **data/local/demo/gameplan.db** and a free loopback port for a Windows demo. The Mac check was runtime testing. Windows verification for this branch was a static review of unchanged launchers and the shared diagnostic, with no new Windows runtime run. [Windows pilot handoff](../study_results/PILOT_HANDOFF.md)

## Changes and data isolation

- The shared smoke check warms the model using the configured context, thinking mode and keep-alive, and reports provider load time.
- The frontend test mock now returns the expected shape when the uncapped-study test opens experimenter controls. The production UI is identical.
- The clone has its own ignored environment, dependencies and demo database. The P01 directory is omitted from its sparse working tree. Its Git tree matches the results commit, and the recorded databases were neither opened nor used for verification.
- Older checkouts and their local files were moved together to a sibling archive outside the project folder. Git links for the archived linked worktrees were repaired and their branch status checked.

## Mac verification

Apple M4, 24 GB unified memory, Metal 4, macOS arm64, Python 3.11.6 and Node 24.16.0. Ollama **0.40.17** reported `gemma4:12b-it-q4_K_M` at **100% GPU**, **8,192** context and a **2h** keep-alive. The Windows pilot used Ollama **0.40.19**. The app's evaluated inference settings match. The demo uses its own port and storage.

The real structured warm-up was **10.8 s**, including **10.01 s** reported as model load. These are single observations on this Mac. The Chrome timings below include rendering the assistant reply and about one polling interval after server completion. All five turns used one actual Gemma call on the legacy route, with no fallback.

| Browser turn | Browser time | Server time |
| --- | ---: | ---: |
| Broad CS2 responsiveness and visibility request | 63.2 s | 62.4 s |
| NVIDIA Reflex explanation | 25.0 s | 24.2 s |
| Navigate to Dynamic Shadows | 24.5 s | 23.8 s |
| Save a lasting frame-rate priority | 30.1 s | 29.6 s |
| Set a temporary visual-quality objective | 55.4 s | 54.6 s |

The live Chrome run verified canonical manual edits in both games, evidence-based CS2 Discover after VALORANT edits, **Why this?** and explanation details, assistant navigation, the broad draft, edited and rejected items, explicit Apply, single-setting History Undo, Pinned access, and a temporary goal alongside a retained lasting priority. The broad turn staged 12 items before review. The selected Apply changed one setting and left the rejected item unchanged. The browser reported no uncaught page errors. A UI reset and a server restart restored the baseline VALORANT demo, with empty histories and no studies.

At **1440 × 900** and **1280 × 800**, the workspace fit within the viewport with no horizontal page overflow. The experimenter header wraps and long CS2 labels can truncate in the split view, especially with a staged badge at smaller widths. A wider capture and hiding Experimenter help. Use Discover, manual edits, or an already staged Changes panel for the live segment. Pre-record broad chat or objective shifts if the segment cannot accommodate the measured waits. Even the tested navigation question used a model call.

The production build and type check passed. **356** backend tests passed with **one** skip. **73** frontend tests and **29** Chrome regression journeys passed. The capped-study tests ran explicitly with `STUDY_TIME_CAPS=enforced` in their own test environment, while the demo remained uncapped. The shared browser preview could not produce frames on two attempts, so live UI and viewport verification used local Chrome through Playwright. An independent Codex review checked the bounded compatibility diff, preserved Windows launchers and data isolation.
