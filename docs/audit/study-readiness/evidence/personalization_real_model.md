# W2b cross-game personalization and Discover integration

## API contract

- `POST /api/games/{game}/relevant-now/stage` accepts `{cardId}` and returns the normal Proposal. Stage uses the server's held card and fresh eligibility checks.
- Relevant Now adds `activeCount`. Render cards with `state` equal to `suggested` or `changed`. The payload can retain recently resolved cards with their original IDs. Cross-game cards carry `triggerGroup: "cross_game"`, `canStage`, `collisionReason`, `transferEvidence`, and `uncertainty`.
- Mark checked accepts `{checkId: card.cardId}` for any inspect card. The existing onboarding check IDs also work.
- Proposal items add nullable `collisionReason`. Edit a colliding key to a free key or resolve its existing binding in Settings before Apply. The server repeats collision validation inside Apply and returns 409 `keybind_collision` on conflict. Reject suppresses a Discover-origin card. Use `reason: "unstage"` to return it to Discover.
- History adds `entryType`, `appliedCount`, `originalProposalCount`, and optional `discoverCard`. For `entryType: "discover_inspection"`, `discoverCard` includes the original snapshot and `liveValue` / `liveDisplay`. Revisit navigates to `discoverCard.settingId` in the entry's `game`. Applied Discover entries remain ordinary `change_batch` records with one Undo action and the source label “Applied from Discover.”
- Profile adds `observed.crossGameEvidence`. Chat adds `crossGameOpportunities` to transfer results. An opportunity conveys the corresponding source and target observations, candidate value/display, eligibility and conflict reason.
