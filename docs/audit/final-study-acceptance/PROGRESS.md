# Final acceptance pass: progress log

| Time | Event |
|---|---|
| 14:54 | Branched `feat/final-study-acceptance` from `d226c19`. The user reported remaining budget: Codex 41% of its 5-hour window (resets in about 4 h), Claude 74% of its 5-hour window (resets in about 2 h). Plan: put more of the work on Claude and keep Codex for two bounded tasks. |
| 15:00 | T3 `isolation: worktree` failed: "Unable to resolve the parent checkout commit", because the thread root is not a git repo. Fallback: R1 tests a `git archive 2a617c2` snapshot in `$TMPDIR` with its own DB and port 20910, so concurrent edits cannot change the code under test. Other workers must not build into `frontend/dist`. |
| 15:00 | Dispatched: R1 simulated participant on full UI A1→B4 with real Gemma (Claude Sonnet 5.5); S1 stress tests and requirements matrix (Claude Sonnet 5.5); X1 §7.4 recovery target and §7.3 model-first (Claude Opus 5.5); C1 §7.1 inspection evidence and Discover rationale (Codex gpt-6.2-sol); C2 §7.2 explanations and priorities UI (Claude Sonnet 5.5). V1, the independent reviewer (Codex), follows R1. |
| 15:00 | §7.5: the private walkthrough export is still unavailable. It lives in `~/Downloads`, which is blocked by a macOS permission prompt, and the user said not to access it. The synthetic replay remains the best documented substitute. |
