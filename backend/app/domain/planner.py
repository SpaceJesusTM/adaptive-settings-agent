"""Full-catalogue coverage planner for scope-aware recommendation generation.

Evaluates every setting in the game's canonical catalogue against the user's weighted dimensions,
current values, locks, staged items, availability rules, and proposability boundaries. Produces an
inspectable coverage ledger so broad/full-setup responses never fabricate totals or sneak personal
controls into AI proposals.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Optional

from ..agent.objective import extreme_goal_hint
from ..agent.scope import ScopePlan, scope_allows_setting
from ..catalog.schema import DIMENSION_LABELS, Setting
from ..domain.profile import ProfileService
from ..domain.store import Store
from ..domain.values import availability_problem, display_value, values_equal

BASIS_FACTOR = {"official": 1.0, "editorial": 0.85}


def _first_valid_target(prefer: list[Any], current: Any) -> Any:
    for v in prefer:
        if not values_equal(v, current):
            return v
    return None


def _manual_reason(s: Setting) -> str:
    if s.controlType == "keybind":
        return "Key bindings are personal ergonomics and are never modified by AI suggestions."
    if s.controlType == "preset":
        return "Video presets overwrite multiple settings at once; inspect individual settings instead."
    if s.controlType == "color":
        return "Crosshair and HUD colors are personal visual preference."
    if not s.rangeVerified:
        return "Slider range is prototype-only (not officially documented), so the assistant explains rather than proposing a number."
    if s.optionsSimulated:
        return "Options depend on your physical display or audio hardware."
    return "Personal or hardware-specific setting — adjust manually if needed."


def _goal_why_for(s: Setting, positive: dict[str, dict[str, Any]]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (dimension, dimensionLabel, why) for the highest-weighted matching hint, if any."""
    best = None
    best_w = -1.0
    for h in s.goalHints:
        entry = positive.get(h.dimension)
        if entry and entry["weight"] > best_w:
            best_w = entry["weight"]
            best = h
    if best is None and s.goalHints:
        best = s.goalHints[0]
    if best is None:
        return None, None, None
    return best.dimension, DIMENSION_LABELS.get(best.dimension, best.dimension), best.why


def build_coverage_audit(
    store: Store,
    profile: ProfileService,
    conn: sqlite3.Connection,
    game: str,
    *,
    weights: dict[str, dict[str, Any]],
    scope_plan: ScopePlan,
    exclude_staged: bool = True,
    protected: frozenset[str] | set[str] = frozenset(),
    exclude_dismissed: bool = False,
) -> dict[str, Any]:
    """Audit the entire game catalogue against active goal weights and safety boundaries."""
    positive = {d: w for d, w in weights.items() if w["weight"] > 0}
    values = store.flat_values(conn, game)
    locked_set = set(store.locks(conn, game))
    hw = store.hardware(conn)
    staged_set = {
        r["setting_id"]
        for r in conn.execute(
            "SELECT i.setting_id FROM proposal_items i JOIN proposals p ON p.id = i.proposal_id "
            "WHERE p.game = ? AND p.status = 'pending' AND i.status = 'pending'",
            (game,),
        )
    } if exclude_staged else set()
    sig = ProfileService.signature(weights)
    dismissed_set = {
        r["setting_id"]
        for r in conn.execute(
            "SELECT setting_id FROM dismissals WHERE game = ? AND signature = ?",
            (game, sig),
        )
    } if exclude_dismissed else set()

    candidates: list[dict[str, Any]] = []
    already_aligned: list[tuple[float, int, dict[str, Any]]] = []
    tradeoff_retained: list[tuple[float, int, dict[str, Any]]] = []
    already_staged: list[dict[str, Any]] = []
    locked_items: list[dict[str, Any]] = []
    unavailable_items: list[dict[str, Any]] = []
    manual_considerations: list[dict[str, Any]] = []
    by_category: dict[str, dict[str, int]] = {}
    evaluated_count = 0
    not_relevant_count = 0

    for s in store.registry.settings(game):
        evaluated_count += 1
        cat_bucket = by_category.setdefault(
            s.category,
            {
                "evaluated": 0,
                "eligible": 0,
                "alreadyAligned": 0,
                "tradeoffRetained": 0,
                "alreadyStaged": 0,
                "locked": 0,
                "unavailable": 0,
                "manual": 0,
            },
        )
        cat_bucket["evaluated"] += 1
        if not scope_allows_setting(scope_plan, s):
            not_relevant_count += 1
            continue
        current = values.get(s.id)

        # Check whether this setting relates to any positive goal dimension (via hints or tags).
        relevant_hints = [h for h in s.goalHints if h.dimension in positive]
        endpoint = extreme_goal_hint(s, scope_plan.objective_strength)
        if endpoint is not None and endpoint.dimension in positive:
            relevant_hints = [endpoint, *(h for h in relevant_hints if h.dimension != endpoint.dimension)]
        relevant_tags = [t for t in s.goalTags if t in positive]
        top_dim, top_dim_label, top_why = _goal_why_for(s, positive)

        if s.id in protected:
            not_relevant_count += 1
            continue

        if not s.aiProposable or s.controlType in ("keybind", "preset"):
            if relevant_hints or relevant_tags:
                cat_bucket["manual"] += 1
                manual_considerations.append(
                    {
                        "settingId": s.id,
                        "label": s.exactLabel,
                        "path": s.canonicalPath,
                        "category": s.category,
                        "currentDisplay": display_value(s, current),
                        "dimension": top_dim,
                        "dimensionLabel": top_dim_label,
                        "why": top_why,
                        "reason": _manual_reason(s),
                        "whatItDoes": s.description,
                        "tradeoffs": s.riskOrTradeoffs,
                    }
                )
            else:
                not_relevant_count += 1
            continue

        if not relevant_hints:
            not_relevant_count += 1
            continue

        if s.id in locked_set:
            cat_bucket["locked"] += 1
            locked_items.append({
                "settingId": s.id,
                "label": s.exactLabel,
                "path": s.canonicalPath,
                "currentDisplay": display_value(s, current),
                "dimension": top_dim,
                "dimensionLabel": top_dim_label,
                "why": top_why,
                "reason": "Locked by you against AI suggestions.",
            })
            continue

        if s.id in staged_set:
            cat_bucket["alreadyStaged"] += 1
            already_staged.append({"settingId": s.id, "label": s.exactLabel, "path": s.canonicalPath})
            continue

        if s.id in dismissed_set:
            not_relevant_count += 1
            continue

        prob = availability_problem(store.registry, s, values, hw)
        if prob:
            cat_bucket["unavailable"] += 1
            unavailable_items.append({
                "settingId": s.id,
                "label": s.exactLabel,
                "path": s.canonicalPath,
                "currentDisplay": display_value(s, current),
                "reason": prob,
            })
            continue

        # Score candidate hints against current value
        scored: list[tuple[float, Any, Any]] = []
        satisfied_dims: list[str] = []
        skipped_minor = False
        for h in relevant_hints:
            w = positive[h.dimension]["weight"]
            if any(values_equal(current, v) for v in h.prefer):
                satisfied_dims.append(h.dimension)
                continue
            target = _first_valid_target(h.prefer, current)
            if target is None:
                continue
            if not scope_plan.include_minor and h.basis == "editorial" and w < 0.8 and s.verificationStatus == "secondary-only":
                skipped_minor = True
                continue
            scored.append((w * BASIS_FACTOR.get(h.basis, 0.8), h, target))

        if not scored:
            if satisfied_dims:
                cat_bucket["alreadyAligned"] += 1
                sat_hint = next((h for h in relevant_hints if h.dimension in satisfied_dims), relevant_hints[0])
                sat_weight = max((positive[d]["weight"] for d in satisfied_dims), default=0.5)
                already_aligned.append((
                    sat_weight,
                    s.order,
                    {
                        "settingId": s.id,
                        "label": s.exactLabel,
                        "path": s.canonicalPath,
                        "category": s.category,
                        "currentDisplay": display_value(s, current),
                        "dimension": sat_hint.dimension,
                        "dimensionLabel": DIMENSION_LABELS.get(sat_hint.dimension, sat_hint.dimension),
                        "why": sat_hint.why,
                        "whatItDoes": s.description,
                        "tradeoffs": s.riskOrTradeoffs,
                    },
                ))
            else:
                # Only minor secondary-only tweaks skipped or no valid non-current target
                not_relevant_count += 1
            continue

        scored.sort(key=lambda t: -t[0])
        best_score, best_hint, target = scored[0]

        # Do not override a higher-or-equal priority dimension that the current value already satisfies:
        # surface honestly as retained due to priority trade-off rather than "already aligned with everything".
        if any(positive[d]["weight"] >= positive[best_hint.dimension]["weight"] for d in satisfied_dims):
            cat_bucket["tradeoffRetained"] += 1
            sat_dim = max(satisfied_dims, key=lambda d: positive[d]["weight"])
            sat_hint = next((h for h in relevant_hints if h.dimension == sat_dim), best_hint)
            tradeoff_retained.append((
                positive[sat_dim]["weight"],
                s.order,
                {
                    "settingId": s.id,
                    "label": s.exactLabel,
                    "path": s.canonicalPath,
                    "category": s.category,
                    "currentDisplay": display_value(s, current),
                    "retainedForDimension": sat_dim,
                    "retainedForLabel": DIMENSION_LABELS.get(sat_dim, sat_dim),
                    "competingDimension": best_hint.dimension,
                    "competingLabel": DIMENSION_LABELS.get(best_hint.dimension, best_hint.dimension),
                    "reason": (
                        f"Kept at {display_value(s, current)} because {DIMENSION_LABELS.get(sat_dim, sat_dim)} "
                        f"takes priority over {DIMENSION_LABELS.get(best_hint.dimension, best_hint.dimension)} ({sat_hint.why})"
                    ),
                    "whatItDoes": s.description,
                    "tradeoffs": s.riskOrTradeoffs,
                },
            ))
            continue

        conflicts = []
        opposing_dims: list[str] = []
        for h in s.goalHints:
            if h.dimension == best_hint.dimension:
                continue
            w_other = weights.get(h.dimension, {}).get("weight", 0.0)
            prefers_target = any(values_equal(target, v) for v in h.prefer)
            if w_other > 0 and not prefers_target:
                conflicts.append(f"You also prioritize {DIMENSION_LABELS[h.dimension]}: {h.why}")
            if w_other < 0 and prefers_target:
                best_score += w_other
                opposing_dims.append(h.dimension)
        if best_score <= 0:
            cat_bucket["tradeoffRetained"] += 1
            ret_dim = opposing_dims[0] if opposing_dims else best_hint.dimension
            tradeoff_retained.append((
                0.5,
                s.order,
                {
                    "settingId": s.id,
                    "label": s.exactLabel,
                    "path": s.canonicalPath,
                    "category": s.category,
                    "currentDisplay": display_value(s, current),
                    "retainedForDimension": ret_dim,
                    "retainedForLabel": DIMENSION_LABELS.get(ret_dim, ret_dim),
                    "competingDimension": best_hint.dimension,
                    "competingLabel": DIMENSION_LABELS.get(best_hint.dimension, best_hint.dimension),
                    "reason": (
                        f"Kept at {display_value(s, current)} due to competing preference weight on "
                        f"{DIMENSION_LABELS.get(ret_dim, ret_dim)} against {DIMENSION_LABELS.get(best_hint.dimension, best_hint.dimension)}."
                    ),
                    "whatItDoes": s.description,
                    "tradeoffs": s.riskOrTradeoffs,
                },
            ))
            continue

        reasons = weights[best_hint.dimension]["reasons"]
        cat_bucket["eligible"] += 1
        candidates.append(
            {
                "settingId": s.id,
                "label": s.exactLabel,
                "path": s.canonicalPath,
                "tabId": s.tabId,
                "category": s.category,
                "currentValue": current,
                "currentDisplay": display_value(s, current),
                "targetValue": target,
                "targetDisplay": display_value(s, target),
                "score": round(best_score, 3),
                "dimension": best_hint.dimension,
                "dimensionLabel": DIMENSION_LABELS[best_hint.dimension],
                "whatItDoes": s.description,
                "whatItDoesSource": s.descriptionSource,
                "why": best_hint.why,
                "whyBasis": best_hint.basis,
                "basedOn": [r["text"] for r in reasons],
                "crossGame": any(r.get("crossGame") for r in reasons),
                "tradeoff": " ".join(filter(None, [s.riskOrTradeoffs] + conflicts)) or None,
                "sourceURL": s.sourceURL,
                "verificationStatus": s.verificationStatus,
                "order": s.order,
            }
        )

    candidates.sort(key=lambda c: (-c["score"], c["order"]))
    already_aligned.sort(key=lambda t: (-t[0], t[1]))
    tradeoff_retained.sort(key=lambda t: (-t[0], t[1]))
    aligned_list = [item for _, _, item in already_aligned]
    tradeoff_list = [item for _, _, item in tradeoff_retained]

    if scope_plan.scope == "focused":
        cap_aligned, cap_manual, cap_status = 3, 2, 2
    elif scope_plan.scope == "category_optimization":
        cap_aligned, cap_manual, cap_status = 6, 4, 4
    else:
        cap_aligned, cap_manual, cap_status = 12, 8, 6

    return {
        "evaluatedCount": evaluated_count,
        "eligibleCount": len(candidates),
        "alreadyAlignedCount": len(aligned_list),
        "tradeoffRetainedCount": len(tradeoff_list),
        "alreadyStagedCount": len(already_staged),
        "lockedCount": len(locked_items),
        "unavailableCount": len(unavailable_items),
        "manualCount": len(manual_considerations),
        "notRelevantCount": not_relevant_count,
        "byCategory": by_category,
        "candidates": candidates,
        "alreadyAlignedItems": aligned_list[:cap_aligned],
        "tradeoffRetainedItems": tradeoff_list[:cap_aligned],
        "alreadyStagedItems": already_staged,
        "lockedItems": locked_items[:cap_status],
        "unavailableItems": unavailable_items[:cap_status],
        "manualConsiderations": manual_considerations[:cap_manual],
    }
