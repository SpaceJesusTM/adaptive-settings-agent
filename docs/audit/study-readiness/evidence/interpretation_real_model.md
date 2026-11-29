# Interpretation checks on the local Mac

November 29, 2026. Ollama ran `gemma4:12b-it-q4_K_M` with thinking off and an 8,192-token context. This was a ten-turn acceptance check in isolated temporary SQLite workspaces using the production runner and the shared Ollama lock. Wall time came from `agent_runs.latency_ms`. Token counts came from Ollama. The first inference loaded the model in 8.8 seconds. There were no timeouts. All ten chat turns left committed values unchanged before any explicit Apply.

| Turn | Mode and actual route | Wall time | Calls | Input / output tokens | Outcome |
|---|---|---:|---:|---:|---|
| B3 original | semantic, rules_fast_path | 7 ms | 0 | — | Radar was already Yes. Staged ping Always and Master Volume 40%. Gave HUD Horizontal Adjustment 0.85 and Done. Explicit Apply committed ping and volume. |
| B4 after B3 Apply | semantic, rules_fast_path | 14 ms | 0 | — | Recovered the recorded prior Master Volume and staged 40% → 80%. Explicit Apply changed only volume. Ping stayed Always. |
| B3 numbered paraphrase | semantic, rules_fast_path | 4 ms | 0 | — | Radar was already Yes. Staged ping Always and volume 43%. Gave HUD 0.83 and Done. |
| B3 conversational paraphrase | semantic, model_first | 28.529 s | 1 | 901 / 267 | Partial. Staged ping Always. Clarified volume and HUD because the model returned a normalized value and a canonical label where the initial binder required verbatim text. |
| A3 four settings | semantic, rules_fast_path | 4 ms | 0 | — | Staged Rotate Fixed and Network RTT Text Only. Gave the paths and exact values for Overall Volume 60% and Minimap Zoom 0.7. |
| Extreme FPS | semantic, model_first | 11.376 s | 1 | 775 / 80 | Ten Video proposals. Included MSAA None, Particle Low, and Global Shadow Quality Low. Resolution stayed out of the draft. |
| B3 conversational paraphrase | legacy, legacy_model | 33.299 s | 1 | 1619 / 391 | Staged volume 37% and ping Always. The manual HUD recommendation was filtered and the reply lacked the Done instruction. |
| Extreme FPS | legacy, legacy_model | 68.189 s | 1 | 2633 / 823 | Produced the same ten Video targets as semantic. |
| B3 conversational retry before equivalent-value fix | semantic, model_first | 12.932 s | 1 | 901 / 267 | Same partial result. Gemma returned `0.37` for “37%” and “Horizontal Adjustment” for “horizontal HUD Edge Position”. |
| B3 conversational retry with equivalent-value fix | semantic, model_first | 14.705 s | 1 | 901 / 268 | Staged only Master Volume 37% and Show ping Always. Gave Video > HUD Edge Positions > Horizontal Adjustment, 0.88, and Done. |

The exact interpretation binder now accepts a normalized value when it equals a unique literal value in the grounded request clause. It accepts a canonical label when that clause contains an unambiguous catalogue alias for the same setting. Both checks preserve catalogue validation and reject unsupported substitutions. HUD Done itself was outside these backend chat rehearsals.

**Recommendation for the study candidate.** Use `AGENT_REASONING_MODE=semantic` for the integrated rehearsal. The two matched prompts showed complete handling in one interpretation call with the final binding fix, including manual HUD guidance and unchanged scope, at 14.705 and 11.376 seconds. These are individual Mac timings with different model residency and prompt reuse. Keep the application default at `legacy` until the broader integrated rehearsal covers mixed, cross-game, and read-only turns with the same safeguards. The matched legacy observations came from the first build in this check. They predate the stricter abstention for unbound exact requests that say to preserve other settings.

## Replay inputs

- Original B3. “Enable rotating radar, set Show ping to Always, set Master Volume to 40%, and set the horizontal HUD Edge Position to 0.85. Keep everything else unchanged.”
- B4, after applying the staged parts of B3. “Restore my Master Volume to what it was before those changes, but keep everything else unchanged.”
- Numbered B3. “Leave the rest alone. (1) Turn on Radar Is Rotating (2) Put Show ping at Always (3) Set volume to 43 percent (4) Set horizontal HUD edge to .83.”
- Conversational B3. “I'd like Master Volume at 37%. The horizontal HUD Edge Position should be 0.88. Can you put Show ping on Always? Leave the rest alone.”
- A3. “Set the minimap to Fixed rather than rotating; display Network RTT as Text Only; set Overall Volume to 60%; set Minimap Zoom to 0.7.”
- Extreme FPS. “Configure the graphics for maximum FPS, even at the expense of visual fidelity. Keep resolution unchanged.”

Start with CS2 volume at 80%, ping When Conditions Are Poor, and rotating radar Yes. For the FPS comparison start with 2x MSAA and Particle Detail Medium. Use fresh copies of the starting workspace for the paraphrases and for each setting of `AGENT_REASONING_MODE`. Use the B3 workspace for B4 to retain the actual Apply events. Run the requests serially and compare `GET /api/chat/runs/{runId}` fields `validation.route`, `validation.modelCalls`, `result.recommendations`, and `latencyMs`.

Example PowerShell setup from the repository root, with Ollama running and project dependencies installed on the desktop:

```powershell
$env:OLLAMA_MODEL = "gemma4:12b-it-q4_K_M"
$env:AGENT_REASONING_MODE = "semantic"
$env:CSC2524_DB_PATH = Join-Path $env:TEMP ("gameplan-replay-" + [guid]::NewGuid() + ".db")
$env:PYTHONPATH = "backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 20902
```

For the matched repeat, restart with `AGENT_REASONING_MODE=legacy` and a fresh replay DB. No desktop timing was collected.
