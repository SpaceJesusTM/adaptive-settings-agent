"""Optional local-model decision stages using factual, bounded inputs."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from ..catalog.schema import DIMENSION_LABELS
from .exact import (
    ExactAction, equivalent_value_quote, exact_actions, exact_alias_ids, exact_setting, preservation_clause,
)
from .explain import explanation_target, named_controls
from .objective import Objective, objective_strength, protected_setting_ids
from .schemas import AssistantDraft, DimensionLit, DraftRecommendation
from .scope import ObjectiveStrength, ScopePlan, graphics_scope

_REQUESTS_CHANGE = re.compile(r"\b(?:fix|adjust|configure|optimi[sz]e|change|set up|help|make|recommend|suggest)\b", re.I)
_ADVICE_REQUEST = re.compile(
    r"^\s*(?:how (?:can|could|should) i (?!(?:find|tell|know|learn|understand|check|see where)\b)"
    r"|what (?:can|could|should) i (?:tweak|change|adjust|set|toggle|try)\b)", re.I,
)
_HARD_WORDS = re.compile(r"\b(?:keep|leave|preserve|alone|unchanged|avoid|never|don't|do not|no changes|without)\b", re.I)


_EXACT_REQUEST = re.compile(
    r"\b(?:set|put|change|switch|adjust|display|restore|revert|return|want|like|should be|"
    r"i need|needs? to (?:be|read)|can you (?:make|show)|could you (?:make|show)|would you (?:make|show))\b",
    re.I,
)
_INFORMATIONAL = re.compile(r"^\s*(?:how|why|what|where|is|are|was|did|tell me)\b", re.I)
_NEGATIVE_ACTION = re.compile(
    r"\b(?:do not|don['’]t|never|without)\s+(?:set|put|change|switch|adjust|display|restore|revert)\b", re.I,
)


class SettingAction(BaseModel):
    control_id: str = Field(description="Exact ID from nearby_menu_entries, in the active game.")
    operation: Literal["set", "restore"]
    clause: int = Field(description="Number of the clause requesting this change.")
    setting_quote: str = Field(description="Copy the words identifying the control verbatim.")
    value_quote: str = Field(description="Copy the requested value verbatim, or use an empty string for restore.")


class Interpretation(BaseModel):
    action: Literal["recommend", "exact", "explain", "navigate", "clarify", "other"] = Field(
        description="recommend for in-game options or adjustments, explain for questions about function."
    )
    objective_clause: int = Field(description="Number of the supplied clause that expresses the current goal. Use 0 if none.")
    dimensions: list[DimensionLit] = Field(default_factory=list, description="Dimensions that express the desired benefit.")
    request_clause: int = Field(description="Number of the clause asking for options or an adjustment. Use 0 if none.")
    exclusion_quotes: list[str] = Field(default_factory=list, description="Verbatim clauses that explicitly protect settings.")
    explanation_quote: str = Field(default="", description="Verbatim explanation request, if any.")
    question: str = Field(default="", description="One short clarification for unresolved consequential ambiguity.")

    actions: list[SettingAction] = Field(default_factory=list)
    strength: ObjectiveStrength = "ordinary"
    scope: Literal["graphics", "focused", "category", "broad", "full"] | None = None
    source_game: Literal["cs2", "valorant"] | None = None
    target_game: Literal["cs2", "valorant"] | None = None
    missing_information: list[str] = Field(default_factory=list)


class Selection(BaseModel):
    choice_numbers: list[int] = Field(default_factory=list, description="Numbers of worthwhile changes in the given candidate rows.")
    reply: str = Field(description="Summarize the decision and most important trade-off in 1–3 sentences.")
    uncertainty: str = Field(default="", description="Relevant unknowns, if any.")


def numbered_clauses(message: str) -> dict[int, str]:
    parts = re.split(r"(?<=[.!?;])\s+|,\s+|\s+(?=without\s+(?:changing|touching|adjusting)\b)",
                     message, flags=re.I)
    return {i: part for i, part in enumerate((p.strip() for p in parts if p.strip()), 1)}


async def interpret(model, trace, game: str, message: str, history: list[str], controls: list[dict],
                    clauses: dict[int, str], timeout: float):
    system = (
        "Interpret the current turn for the active game's in-game settings menu. Stay inside this menu. "
        "Classify a request for options as recommend; a question about a control's function as explain. "
        "Use the user's desired effect to choose a dimension, even if they do not know the name of a setting. "
        "The menu entries are context, not additional intent. Clarify only ambiguities that would materially change advice. Preserve exclusions, "
        "and keep the current objective separate from accepted costs, habitual preferences and quoted examples. "
        "Point to the numbered clauses for the goal and request; copy exclusion or explanation words verbatim. "
        "Prior messages are context only. Do not invent a desired value, prior value or new preference. "
        "For literal requested changes use action exact and include every explicit item, including manual settings. "
        "Use only the supplied IDs. Copy the setting phrase and value words from the clause; leave value_quote "
        "empty for restore. For broad improvements use recommend and only return goal dimensions and scope. "
        "Keep ordinary, competitive (performance with visibility), max_fps, max_fidelity, and balanced distinct. "
        "Only use an extreme strength when the player explicitly requests an extreme. "
        "Record applicable constraints and direction between games. Empty lists mean nothing is missing."
    )
    invoker = model.with_structured_output(Interpretation, method="json_schema", include_raw=True)
    out = await trace.invoke("interpret", invoker, [
        SystemMessage(system),
        HumanMessage(json.dumps({
            "game": game, "recent": history[-4:], "request": message, "clauses": list(clauses.items()),
            "dimensions": DIMENSION_LABELS, "nearby_menu_entries": controls,
        }, ensure_ascii=False)),
    ], timeout=timeout)
    parsed = out.get("parsed") if isinstance(out, dict) else out
    return parsed if isinstance(parsed, Interpretation) else None


def evidence_span(message: str, quote: str, *, minimum: int = 5) -> str:
    phrase = quote.strip()
    if len(phrase) < minimum:
        return ""
    pattern = rf"(?<![\w.]){re.escape(phrase)}(?!\w|\.\d)"
    match = re.search(pattern, message, re.I)
    return match[0] if match else ""


def model_exact_actions(store, game, message, parsed, clauses, control_ids, candidates_for):
    """Bind each suggested operation to the current turn and a retrieved catalogue control."""
    rules_actions, _ = exact_actions(store, game, message)
    actions = list(rules_actions)
    unknown = []
    for action in parsed.actions[:24]:
        setting = store.registry.setting(game, action.control_id)
        if action.control_id not in control_ids or setting is None:
            unknown.append(action.setting_quote)
            continue
        indexed = clauses.get(action.clause, "")
        matches = []
        for clause in dict.fromkeys((indexed, *clauses.values())):
            setting_quote = evidence_span(clause, action.setting_quote, minimum=3)
            raw = action.value_quote.strip().rstrip(".!?")
            value = evidence_span(clause, raw, minimum=1)
            if not value and action.operation == "set":
                value = equivalent_value_quote(setting, clause, raw)
            if not setting_quote and exact_alias_ids(game, clause) == {setting.id}:
                if exact_setting(store, game, action.setting_quote) == setting:
                    setting_quote = action.setting_quote
            if setting_quote and (value or action.operation == "restore"):
                matches.append((clause, setting_quote, value))
        if not matches:
            unknown.append(action.setting_quote)
            continue
        clause, setting_quote, value = matches[0]
        resolved = exact_setting(store, game, setting_quote)
        named = {s.id for s in named_controls(store, game, setting_quote)}
        candidates = {resolved.id} if resolved else named or candidates_for(setting_quote)
        if (len(candidates) != 1 or action.control_id not in candidates
                or not _EXACT_REQUEST.search(clause) or _INFORMATIONAL.search(clause) or _NEGATIVE_ACTION.search(clause)):
            unknown.append(setting_quote)
            continue
        if action.operation == "restore" and not (
            re.search(r"\b(?:restore|revert|return|back)\b", clause, re.I)
            and re.search(r"\b(?:previous|before|earlier)\b", clause, re.I)
        ):
            unknown.append(setting_quote)
            continue
        candidate = ExactAction(action.control_id, value, action.operation)
        if candidate not in actions:
            # A verified direct clause takes priority over the model's re-parsing of that clause.
            direct_for_clause, _ = exact_actions(store, game, clause)
            if not any(d.setting_id == action.control_id for d in direct_for_clause):
                actions.append(candidate)
    return actions, unknown


def apply_interpretation(store, game, message, objective, scope, protected, parsed, clauses):
    """Use model semantics for relevance. Exact constraints and eligibility stay in code."""
    if parsed is None:
        return objective, scope, protected, None
    if parsed.action in {"explain", "navigate", "other"} and not objective.explicit:
        scope = replace(scope, scope="explain_only", max_recs=0, auto_stage=False)
    if parsed.action == "clarify" and parsed.question and not objective.explicit:
        return objective, scope, protected, AssistantDraft(intent="clarify", reply=parsed.question)
    clause = clauses.get(parsed.objective_clause, "")
    dims = list(dict.fromkeys(parsed.dimensions))[:5]
    explanation = evidence_span(message, parsed.explanation_quote) or objective.explanation
    objective = replace(objective, explanation=explanation)
    grounded_protections = set()
    unresolved = False
    for quote in parsed.exclusion_quotes[:4]:
        span = evidence_span(message, quote)
        if not span or preservation_clause(span) or not _HARD_WORDS.search(span):
            continue
        controls = protected_setting_ids(store, game, span) | {s.id for s in named_controls(store, game, span)}
        grounded_protections.update(controls)
        if not controls:
            unresolved = True
    protected |= grounded_protections
    if unresolved and parsed.action == "recommend":
        return objective, scope, protected, AssistantDraft(
            intent="clarify", reply="Which setting or settings should stay unchanged?",
        )
    if parsed.action == "recommend" and clause and dims:
        # Direct detection wins when the current turn makes a literal trade-off explicit.
        strength = objective.strength if objective.strength != "ordinary" else objective_strength(clause, dims)
        if strength == "ordinary" and parsed.strength in {"competitive", "balanced"}:
            strength = parsed.strength
        if strength == "max_fps":
            dims = ["performance", *(d for d in dims if d not in {"performance", "visual_quality"})]
        elif strength == "max_fidelity":
            dims = ["visual_quality", *(d for d in dims if d not in {"performance", "visual_quality"})]
        objective = replace(objective, text=clause, dimensions=dims, explicit=True, strength=strength)
        if scope.scope == "explain_only":
            request = clauses.get(parsed.request_clause, "")
            requested_options = request and (
                (_REQUESTS_CHANGE.search(request) and not _HARD_WORDS.match(request))
                or any(_ADVICE_REQUEST.match(part) for part in clauses.values())
            )
            scope = replace(scope, scope="category_optimization", max_recs=8,
                            auto_stage=bool(requested_options),
                            reason="Objective inferred from the current request.")
        domain = scope.setting_domain
        if graphics_scope(clause) or parsed.scope == "graphics":
            domain = "graphics"
        scope = replace(scope, inferred_dimensions=dims, objective_strength=strength, setting_domain=domain)
    return objective, scope, protected, None


async def select_candidates(model, trace, *, game, message, objective, candidates, maximum):
    rows = [
        [index, c["label"], c["currentDisplay"], c["targetDisplay"], c["dimensionLabel"], c["why"], c["tradeoff"]]
        for index, c in enumerate(candidates, 1)
    ]
    invoker = model.with_structured_output(Selection, method="json_schema", include_raw=True)
    out = await trace.invoke("select", invoker, [
        SystemMessage(
            "Review candidate adjustments in a game-settings simulator. Select every candidate that materially helps "
            "the current request, up to the cap. Skip unrelated diagnostics and changes for a priority the user is "
            "willing to trade away. Use indices only. The player will explicitly apply any chosen changes. "
            "Describe the main trade-off and keep uncertainty honest. Never claim a value was applied or benchmarked."
        ),
        HumanMessage(json.dumps({"game": game, "request": message, "objective": objective,
                                 "cap": maximum, "rows": rows}, ensure_ascii=False)),
    ])
    parsed = out.get("parsed") if isinstance(out, dict) else out
    if not isinstance(parsed, Selection):
        return None
    recs = []
    for number in dict.fromkeys(parsed.choice_numbers):
        if not 1 <= number <= len(candidates) or len(recs) >= maximum:
            continue
        row = candidates[number - 1]
        recs.append(DraftRecommendation(
            setting_id=row["settingId"], proposed_value=str(row["targetValue"]),
            why_for_goal=row["why"], tradeoff_note=row["tradeoff"], goal_dimension=row["dimension"],
            confidence="medium" if row["whyBasis"] == "official" else "low",
        ))
    return AssistantDraft(intent="recommend", reply=parsed.reply, recommendations=recs,
                          knowns_and_unknowns=parsed.uncertainty)
