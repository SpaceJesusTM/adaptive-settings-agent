# GamePlan researcher worksheet v1

Record the pseudonym, `studyId`, block, `taskId` and `attemptId`. Use the actual attempt ID when a measure refers to a task, including retries. For study-wide pre/interview records omit the two task IDs. For block-wide measures capture the block and all four attempt IDs in `responses` and optionally attach the record to the block's last attempt. Record dates/times, actual denominators, N/A with reason, and missing observations. Keep the researcher keys off the participant's screen.

The experimenter panel accepts generic instrument names and raw JSON. Store a separate assessment for each instrument or block via `POST /api/study/studies/{studyId}/assessments` with `{instrument, taskId?, attemptId?, responses}`. A local worksheet with the same IDs can be joined to the export.

## Pre-questionnaire (`pre`)

| Field | Record |
| --- | --- |
| PC gaming frequency | Raw response |
| AI assistant use frequency | Raw response |
| Familiarity with VALORANT and CS2 | Individual 1–7 responses |
| Comfort configuring advanced graphics | 1–7 |
| Previously used AI to configure settings | Yes/no |
| Prior comprehension | Eight items below, mixed game order, raw answers and item score |

Allow “don't know.” Use the pre order A-Q1, B-Q3, A-Q4, B-Q2, A-Q2, B-Q4, A-Q3, B-Q1 or record the order actually used. Keep feedback and recognition prompts until after assessment.

## Closed-book comprehension (`comprehension`)

Immediately after each block, hide Chat, Workspace and setting descriptions. Ask the four game questions, allow uncertainty, and give no feedback before completion. Each row lists two independently scored components. Award one point per correct component and zero for incorrect or unknown. Keep raw pre and post answers, component scores, totals out of eight per game and item-level post-minus-pre changes.

The setting ID column joins each item to the export: check whether the participant used or deliberately inspected that setting (`setting_inspected` UI events, or a change batch) before answering the post item.

| Item | Setting ID | Ask | Researcher key |
| --- | --- | --- | --- |
| A-Q1 | `val.video.anti_aliasing` | What does anti-aliasing do, and what is a downside of increasing it? | Reduces jagged edges. Higher graphics workload or lower FPS. |
| A-Q2 | `val.video.texture_quality` | What does Texture Quality affect, and what is one possible cost of increasing it? | Surface texture detail or resolution. Increased VRAM or rendering demand. |
| A-Q3 | `val.video.anisotropic_filtering` | Why might someone use a higher anisotropic filtering value, and what is its potential cost? | Sharper oblique or distant textures. Increased rendering work or potential FPS cost. |
| A-Q4 | `val.video.network_rtt` | What does Network RTT measure, and does displaying it improve the connection? | Client–server round-trip latency. The display is diagnostic and does not itself improve latency. |
| B-Q1 | `cs2.video.msaa` | What does multisampling anti-aliasing do, and what is a downside of increasing it? | Smooths jagged geometry edges. Higher sampling adds rendering cost or reduces FPS. |
| B-Q2 | `cs2.video.shader_detail` | What does Shader Detail affect, and why might you lower it? | Surface lighting or shading complexity. Lower graphics workload or higher FPS in exchange for visual quality. |
| B-Q3 | `cs2.video.ambient_occlusion` | What does Ambient Occlusion do, and why might you disable it? | Local/contact shadows or depth. Disabling reduces graphics work and sacrifices lighting detail. |
| B-Q4 | `cs2.game.telemetry_ping` | What does Show ping display, and does displaying it improve the connection? | Round-trip server latency. The display is diagnostic and does not itself improve latency. |

## Feature recognition (`recognition`)

“Which of these controls were available in the settings menu you just used? Select all you believe were present. It is fine not to know.”

| Order | A bank | A setting ID | B bank | B setting ID |
| ---: | --- | --- | --- | --- |
| 1 | Auto-adjust Minimap Contrast | – (distractor) | Dynamic Footstep Amplification | – (distractor) |
| 2 | Instability Indicators | `val.general.instability_indicators` | Streamlined Push To Talk | `cs2.audio.streamlined_ptt` |
| 3 | VOIP Ducks Music | `val.audio.voip_ducks_music` | Show Team ID Through Walls | `cs2.game.show_team_id` |
| 4 | Adaptive Footstep Equalizer | – (distractor) | Adaptive Radar Contrast | – (distractor) |
| 5 | Game to Render Latency | `val.video.game_to_render_latency` | Perspective Correction | `cs2.audio.perspective_correction` |
| 6 | Crosshair Motion Smoothing | – (distractor) | Automatic Network Region Switching | – (distractor) |
| 7 | First Person Handedness | `val.general.first_person_handedness` | Predict Kill Ragdolls | `cs2.game.predict_ragdolls` |
| 8 | Automatic Network Region Switching | – (distractor) | Automatic Crosshair Motion Smoothing | – (distractor) |

Researcher key for both banks is **2, 3, 5, 7 real** and **1, 4, 6, 8 distractors**. Distractors exist in no catalogue, so they have no setting ID. For each real item, look up its setting ID in the export's `events` (`setting_inspected` or a change batch with that `setting_id` during the block) to decide "used or deliberately inspected". Retain selections for all eight and whether each real control was used or deliberately inspected during the block. Count hits /4, false alarms /4, and hits among unused real controls divided by the actual unused-real count. Record N/A if all real controls were used. Provide the bank in order without annotations.

## Novel canonical navigation (`navigation_probe`)

Start each probe from the same neutral top-level screen with assistance hidden and search available. Ask the participant to locate the chosen control without changing it. Time independently for up to 60 seconds. Record target, substitution and reason, start screen, success, time, and menu, search and jump actions.

Enter each probe with `POST /api/study/studies/{studyId}/notes` (experimenter header) as kind `navigation_probe`; the experimenter panel's note types do not take a target or times: `{kind: "navigation_probe", text, target, startTs, endTs, outcome?, attemptId?}`. `target` is the control's setting ID, `startTs` and `endTs` are ISO timestamps with a zone (end after start), `outcome` is free text such as `found`, `timed_out` or `substituted`, and `text` holds the researcher's notes. Give the block's last `attemptId`, or omit it to attach the probe to Free Exploration. The export keeps it as a `navigation_probe` event (`source: "note"`, actor experimenter, payload with `target`, `startTs`, `endTs`, `outcome`), joinable by `attempt_id` or `workspace_id = free:{studyId}`. Join the participant's `menu_navigated`, search and `setting_inspected` events in `[startTs, endTs]` to count menu, search and jump actions.

| Block | Primary | First reserve | Second reserve |
| --- | --- | --- | --- |
| A | Packet Loss (Video → Stats) | Total Frame Time | Client FPS |
| B | Show network problems (Game → Telemetry) | Show frame time and FPS | Buffering to smooth over packet loss / jitter |

Choose the first control unused in that block. If all were used, label the chosen control previously used and record it separately from novel performance.

## NASA Raw TLX and ratings

For each block, use the official form and collect mental demand, physical demand, temporal demand, performance, effort and frustration. Record each 0–100 in increments of five. Performance runs from good to poor. Compute the unweighted mean of all six and preserve the individual values. Skip weighting comparisons. Use instrument `raw_tlx`. [NASA paper-and-pencil form](https://www.nasa.gov/wp-content/uploads/2026/03/nasa-tlx-v1-0-searchable-text-and-forms.pdf)

Use `common_ratings` after each block and `adaptive_ratings` after B. Record each as 1 (strongly disagree) through 7 (strongly agree), or N/A with a reason. Keep individual ratings.

| Code | Common items |
| --- | --- |
| C1 | I could easily find the settings I needed. |
| C2 | I understood what the settings I configured actually do. |
| C3 | I was confident that my configuration achieved my objective. |
| C4 | I felt in control of my final configuration. |
| C5 | The interface behaved predictably. |
| C6 | I would find this interface useful when configuring a game. |

| Code | Adaptive-only items |
| --- | --- |
| B1 | The assistant’s recommendations matched my intentions. |
| B2 | The assistant understood my existing preferences. |
| B3 | The assistant helped me discover settings I might otherwise have overlooked. |
| B4 | I understood why the assistant offered its suggestions. |
| B5 | The assistant provided help at appropriate times. |

## Personal setup and transfer ledger (`personal_priorities`, `b1_transfer`)

After A1 and B1, ask which choices matter most and why, away from the assistant. Record the wording. In B1, record spontaneous Discover discovery, non-discovery, or facilitator introduction after timing.

| Row key | Evidence to record |
| --- | --- |
| B1 attempt and selected A1 attempt/snapshot | Link the confirmed A1 priority and reasoning to A1 setting IDs and supporting source change events. |
| One row per mappable priority | Source and destination setting, mapping and rationale, target action and relevant card, run or proposal item. Record participant-confirmed relevance. |
| Outcome | Recognized, partial, missed or incorrect. Record whether proactive or requested, and perceived usefulness. Document an unavailable or unsafe mapping as inapplicable. Leaving a default alone gives no durable preference evidence. |

## B2/B3 item coding and final interview

For `b2_item_coding`, one row per unique setting/value suggestion includes `attemptId`, setting ID, proposed value, moment and baseline, run/card/proposal/item ID, eligibility, participant constraints, rationale, and outcome. Code correctness/usefulness as correct/useful, reasonable trade-off, incorrect, unnecessary or unscorable. Distinguish stageable, manual guidance and already-aligned items. Report distinct needed core controls correctly addressed /6, useful recommendations / all scorable recommendations, and omissions. Keep acceptance unchanged, edited acceptance, rejection, ignored and unresolved in a separate outcome column.

For `b3_exact_coverage`, record the four requested items, proposal or manual guidance for each, correctness, and whether each was committed. Across B, code explanation function, intent relevance, trade-offs and uncertainty as correct, partial, incorrect or missing. Record viewed explanations, setting jumps, corrections, stale proposals, temporary goals mistaken for preferences, and hints/interventions. Keep observed user choices alongside correctness coding.

For `final_interview`, use roughly five minutes. Ask which interface the participant prefers and why, what felt faster/slower, what they discovered or understood, where help missed or misunderstood, when they felt in control or overly reliant, whether proactive help was useful or intrusive, and what they would change. Anchor follow-ups to concrete events. Keep genuine comments with observation IDs and mark prompted responses.

Assessment wording comes from sections 6–8 of the November 23 instrument. [Pilot Tasks and Measures](https://docs.google.com/document/d/1sWsUEzCZHaNUqLwu4m25ar6WPB-jTkY_LmmgkaOIxpo/edit?tab=t.hbw4v1dr2h5o)
