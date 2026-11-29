# Final study-acceptance pass: plan and ownership

Branch `feat/final-study-acceptance`, based on `d226c19`. The brief for this pass is the user's "Final multi-agent acceptance audit and completion pass" (Nov 29, 2026). The earlier brief, `../GamePlan_Study_Readiness_Implementation_Brief.md`, still applies, and the `docs/audit/study-readiness/PLAN.md` ground rules (D1–D7, no state-changing git, the coordinator commits) carry over.

## Roles

| ID | Model | Role | Owns |
|---|---|---|---|
| R1 | Claude Sonnet 5.5 | Simulated participant: full A1→B4 run through the real browser UI (Playwright, headless Chromium) with real Gemma. Also does the §7.6 UI acceptance checks. | Its own worktree or temp dirs. Writes only `docs/audit/final-study-acceptance/RUNNER_REPORT.md` and its scripts under `frontend/e2e/acceptance/`. |
| S1 | Claude Sonnet 5.5 | Study-system stress tests (§6) and the requirement-by-requirement matrix against the original brief (§7.7). No Ollama. | `backend/tests/test_acceptance_*.py`, `docs/audit/final-study-acceptance/{REQUIREMENTS_MATRIX,STRESS_TESTS}.md` |
| X1 | Claude Opus 5.5 | §7.4 task-scoped recovery target, then §7.3 local-model-first improvement and evaluation. Real Gemma only after R1 is done; use the lock. | `backend/app/agent/**` except `explain.py`, `backend/tests/test_interpretation_*.py`, `test_recovery_*.py`, `docs/audit/final-study-acceptance/MODEL_FIRST.md` |
| C1 | Codex gpt-6.2-sol | §7.1 A1 inspections as weak personalization evidence for B1 Discover; Discover rationale concision. | `backend/app/study/fixtures.py` (inspection copy), `backend/app/domain/{observations,cross_game,recommender}.py`, `backend/tests/test_personalization_inspection*.py` |
| C2 | Claude Sonnet 5.5 | §7.2 concise, consistent explanations (chat, comparison, explanation cards); My Priorities / System Understanding usefulness. | `frontend/src/**` (no e2e), `backend/app/agent/explain.py` |
| V1 | Codex gpt-6.2-sol | Independent reviewer of R1's run against the protocol and rubric; reconstructs the export independently. Starts after R1. | `docs/audit/final-study-acceptance/REVIEWER_REPORT.md`, a verification script under `scripts/` |

## Rules specific to this pass

- R1 tests the `d226c19` behaviour in isolation. Other workers must **not** run `npm run build` into `frontend/dist` in the shared checkout. To verify a build, use `npx vite build --outDir "$TMPDIR/gp-build"` instead.
- Ollama access is serialized with `mkdir /private/tmp/gameplan-ollama.lock` and released with `rmdir` afterwards. R1 holds it first. X1 runs real comparisons only after R1 has released it.
- Rehearsal pseudonyms are `R2`…`R9` and never `P01`. Every agent session is labelled a simulated or developer rehearsal. Raw exports, screenshots and DBs stay outside Git, in `$TMPDIR` or the scratchpad.
- Do not open `~/Downloads` or `~/Documents`, and nothing that could raise a macOS permission prompt. The private walkthrough export remains unavailable (§7.5).
- Shared-file patches must be small and must re-read the file first. Never rewrite another owner's file wholesale.
