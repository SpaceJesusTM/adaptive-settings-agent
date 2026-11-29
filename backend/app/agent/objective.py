"""Shared interpretation of current objectives and explicit setting exclusions."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..catalog.schema import GoalHint, Setting
from .scope import ObjectiveStrength, graphics_scope
from .intent import detect_dimensions, detect_explicit_memory, is_goal_statement, is_speculative, is_temporary_scope

SETTING_ALIASES: dict[str, dict[str, str]] = {
    "valorant": {
        "minimap": "val.general.rotate",
        "minimap orientation": "val.general.rotate",
        "minimap rotation": "val.general.rotate",
        "volume": "val.audio.overall_volume",
        "crosshair color": "val.crosshair.primary_color",
        "crosshair colour": "val.crosshair.primary_color",
    },
    "cs2": {
        "radar rotation": "cs2.game.radar_rotating",
        "rotating radar": "cs2.game.radar_rotating",
        "volume": "cs2.audio.master_volume",
        "horizontal hud edge position": "cs2.video.hud_edge_x",
        "horizontal hud edge": "cs2.video.hud_edge_x",
        "vertical hud edge position": "cs2.video.hud_edge_y",
        "vertical hud edge": "cs2.video.hud_edge_y",
        "crosshair color": "cs2.crosshair.xhair_color_hex",
        "crosshair colour": "cs2.crosshair.xhair_color_hex",
    },
}

_SPLIT = re.compile(
    r"[.!?;]+(?:\s+|$)|,?\s+\b(?:but|also|and)\s+(?="
    r"(?:tonight|today|for now|for this (?:session|match|game)|i still (?:need|want)|explain|tell me|remember|keep\b|leave\b|don['’]t\b|do not\b))"
    r"|(?:\s*,\s*|\s+)(?=without\s+(?:changing|touching|adjusting|modifying)\b)",
    re.I,
)
_ACCEPTED_COST = re.compile(
    r"\b(?:(?:i (?:can|could|am willing to)|i['’]m willing to)\s+)?"
    r"(?:give up|sacrifice|trade|lose|accept)\s+[^.!?;]{1,90}?\s+(?:if|for|to)\s+",
    re.I,
)
_DURABLE_OR_PREFERENCE = re.compile(
    r"^\s*(?:also\s+)?(?:remember|from now on|don't forget|keep in mind|"
    r"i\s+(?:normally|usually|always|prefer|value|would rather|care more|don['’]t (?:really )?care|do not (?:really )?care))\b",
    re.I,
)
_NOT_OBJECTIVE = re.compile(r"^\s*(?:also\s+)?(?:keep|leave|don['’]t|do not|avoid|without\s+(?:changing|touching|adjusting|modifying)|everything except|"
    r"i (?:want|need) to keep|that recommendation was wrong)\b", re.I)
_TEMPORARY_END = re.compile(
    r"^\s*(?:(?:actually|okay|ok|now)[, ]+)?(?:"
    r"(?:clear|end|drop|stop|forget)(?:\s+about)?\s+(?:my |the |this |that )?(?:temporary |current |session )?(?:goal|objective)"
    r"|(?:go |switch |return )?back to (?:my |the )?usual (?:priorities|preferences)"
    r")\s*[.!?]*$", re.I,
)
_PROTECT = re.compile(
    r"\b(?:keep|leave|preserve)\s+(?P<keep>(?:(?!\b(?:keep|leave|preserve)\b)[^.!?;]){1,180}?)\s+"
    r"(?:unchanged|as (?:it|they) (?:is|are)|exactly as (?:it|they) (?:is|are)|the same|alone)\b"
    r"|\b(?:i (?:want|need) to keep|keep) (?P<shadows>(?:my |the )?(?:global |dynamic )?shadows)\s+because\b"
    r"|\b(?:(?:don['’]t|do not|never)\s+(?:change|touch|adjust|modify)|"
    r"without\s+(?:changing|touching|adjusting|modifying))\s+(?P<avoid>[^.!?;]{1,155})",
    re.I,
)
_END_PROTECTION = re.compile(
    r",?\s+(?:and |also )?(?:explain|tell me|remember|but|then)\b"
    r"|,?\s+(?:and\s+)?(?:(?:just|only|please|also)\s+)?(?:set|change|adjust|switch|put|display|enable|disable|turn|"
    r"restore|revert|reset|optimi[sz]e|configure|improve|boost|reduce|fix|make|help|recommend|suggest|keep|leave|preserve|tune)\b"
    r"|,\s+(?:i\s+(?:want|need|would\s+like|['’]d\s+like)|show\s+\S+\s+(?:as|to|at))\b",
    re.I,
)
_CATCHALL_PROTECT = re.compile(
    r"^(?:anything else|everything else|the rest|any other settings|all other settings|the other (?:edits?|changes?))\b",
    re.I,
)


_INTENSIFIER = (
    r"(?:(?:absolute\s+)?(?:max(?:imum)?|highest|fastest|most|top|peak|ultimate|best)(?:\s+possible)?"
    r"|as (?:high|fast|much|many) as (?:possible|i can))"
)
_FRAME_RATE = r"(?:fps|frame[ -]?rates?|frames(?: per second)?)"
_FIDELITY = r"(?:visual (?:quality|fidelity)|graphics(?: quality)?|image quality|rendering quality|fidelity)"
_MAX_FPS = re.compile(
    rf"\b{_INTENSIFIER}\s+{_FRAME_RATE}\b|\b(?:maximi[sz]e|max\s+out)\s+(?:the\s+|my\s+)?{_FRAME_RATE}\b"
    rf"|\b{_FRAME_RATE}\b[^.!?;]{{0,45}}\b(?:at all costs|above all else|as (?:high|fast|much) as (?:possible|i can))\b"
    rf"|\bas (?:many|high)\s+{_FRAME_RATE}\b[^.!?;]{{0,25}}\bas (?:possible|i can)\b"
    rf"|\bevery\s+(?:last|single)\s+(?:frame|fps)\b"
    rf"|\ball\s+(?:the\s+)?(?:frames|fps)\s+(?:i can|possible)\b",
    re.I,
)
_MAX_FIDELITY = re.compile(
    rf"\b{_INTENSIFIER}\s+{_FIDELITY}\b|\b(?:maximi[sz]e|max\s+out)\s+(?:the\s+|my\s+)?{_FIDELITY}\b"
    rf"|\b(?:highest|ultra) settings\b[^.!?;]{{0,30}}(?:quality|fidelity|graphics)"
    rf"|\b{_FIDELITY}\b[^.!?;]{{0,40}}\b(?:at all costs|as high as (?:possible|i can))\b", re.I,
)
_BALANCE = re.compile(r"\b(?:balanc(?:e|ed|ing)|middle ground|compromise)\b", re.I)


def objective_strength(text: str, dimensions: list[str]) -> ObjectiveStrength:
    if "performance" in dimensions and "visual_quality" in dimensions and _BALANCE.search(text):
        return "balanced"
    if "performance" in dimensions and _MAX_FPS.search(text):
        return "max_fps"
    if "visual_quality" in dimensions and _MAX_FIDELITY.search(text):
        return "max_fidelity"
    if "visibility" in dimensions and {"performance", "input_latency"}.intersection(dimensions):
        return "competitive"
    if "performance" in dimensions and "visual_quality" in dimensions:
        return "balanced"
    return "ordinary"


# The catalogue ranks ordinary compromises first. These endpoints order the controls whose rendering
# trade-offs differ by intensity. Avoid extrapolating to resolution, frame caps or arbitrary sliders.
FPS_VSYNC_OFF = {"cs2.video.vsync": "0", "val.video.vsync": "off"}
_FPS_ENDPOINTS = {
    "cs2.video.msaa": "0",
    "cs2.video.global_shadow_quality": "0",
    "cs2.video.model_texture_detail": "0",
    "cs2.video.texture_filtering": "0",
    "cs2.video.particle_detail": "0",
    "cs2.video.fsr": "4",
    "val.video.material_quality": "low",
    "val.video.texture_quality": "low",
    "val.video.detail_quality": "low",
    "val.video.ui_quality": "low",
    "val.video.anti_aliasing": "none",
    "val.video.anisotropic_filtering": "1x",
}
_FIDELITY_ENDPOINTS = {
    "cs2.video.msaa": "8",
    "cs2.video.global_shadow_quality": "3",
    "cs2.video.model_texture_detail": "2",
    "cs2.video.texture_filtering": "5",
    "cs2.video.shader_detail": "1",
    "cs2.video.particle_detail": "3",
    "cs2.video.ambient_occlusion": "3",
    "cs2.video.parallax_occlusion": "1",
    "cs2.video.hdr": "-1",
    "cs2.video.fsr": "0",
    "val.video.anisotropic_filtering": "16x",
}


def extreme_goal_hint(setting: Setting, strength: ObjectiveStrength) -> GoalHint | None:
    if strength == "max_fps":
        dimension, endpoint = "performance", FPS_VSYNC_OFF.get(setting.id) or _FPS_ENDPOINTS.get(setting.id)
        why = ("Disabling V-Sync removes the refresh-rate limit imposed by display synchronization. It can cause screen tearing."
               if setting.id in FPS_VSYNC_OFF
               else "This is the lowest rendering-cost option for this control. It can reduce visual detail or clarity.")
    elif strength == "max_fidelity":
        dimension, endpoint = "visual_quality", _FIDELITY_ENDPOINTS.get(setting.id)
        why = "This is the highest-fidelity option for this control. It may cost rendering performance."
    else:
        return None
    if endpoint is None or not any(o.value == endpoint for o in setting.validOptions or []):
        return None
    return GoalHint(dimension=dimension, prefer=[endpoint], why=why,
                    basis="official" if setting.id in FPS_VSYNC_OFF else "editorial")


@dataclass(frozen=True)
class Objective:
    text: str
    dimensions: list[str]
    explanation: str | None
    clear: bool
    explicit: bool
    strength: ObjectiveStrength = "ordinary"


_QUOTE = re.compile(r""" "[^"\n]+" | “[^”\n]+” | (?<!\w)'[^'\n]+'(?!\w) """, re.X)
_QUOTED_EXAMPLE = re.compile(r"\b(?:example|hypothetical|quote|someone wrote|someone said|imagine someone|suppose someone|what if someone)\b", re.I)


def quoted_as_example(message: str) -> bool:
    return bool(_QUOTE.search(message) and _QUOTED_EXAMPLE.search(_QUOTE.sub("", message)))


def interpret_objective(message: str) -> Objective:
    if quoted_as_example(message):
        return Objective("", [], None, False, False)
    clauses = [part.strip(" ,") for part in _SPLIT.split(message.strip()) if part.strip(" ,")]
    clear = bool(_TEMPORARY_END.fullmatch(message))
    explanation = next((p for p in clauses if re.match(r"^(?:also\s+)?(?:explain|tell me what)\b", p, re.I)), None)
    current = [
        p for p in clauses
        if not _NOT_OBJECTIVE.search(p)
        and not re.match(r"^(?:also\s+)?(?:and\s+)?(?:explain|tell me what|where|why|what does|what are the downsides)\b", p, re.I)
        and (not _DURABLE_OR_PREFERENCE.search(p) or is_temporary_scope(p))
    ]
    text = ". ".join(current)
    positive = []
    for clause in current:
        cost = _ACCEPTED_COST.search(clause)
        if cost and detect_dimensions(clause[cost.end():]):
            clause = clause[:cost.start()] + clause[cost.end():]
        positive.append(re.split(r"\b(?:willing to sacrifice|at the cost of|at the expense of)\b", clause,
                                 maxsplit=1, flags=re.I)[0])
    positive_text = ". ".join(positive)
    dims = detect_dimensions(positive_text)
    if _MAX_FPS.search(positive_text) and "performance" not in dims:
        dims.insert(0, "performance")
    if _MAX_FIDELITY.search(positive_text) and "visual_quality" not in dims:
        dims.insert(0, "visual_quality")
    strength = objective_strength(positive_text, dims)
    if strength == "max_fps":
        dims = ["performance", *(d for d in dims if d not in {"performance", "visual_quality"})]
    elif strength == "max_fidelity":
        dims = ["visual_quality", *(d for d in dims if d not in {"performance", "visual_quality"})]
    explicit = bool(text and not clear and not is_speculative(text) and is_goal_statement(text, dims))
    return Objective(text, dims, explanation, clear, explicit, strength)


def objective_takes_precedence(text: str) -> bool:
    return bool(is_temporary_scope(text) or re.search(r"\b(configure|optimi[sz]e|make|set me up|instead)\b", text, re.I))


def _matched_protected_ids(settings: list[Setting], game: str, raw_terms: str) -> set[str]:
    terms = raw_terms.lower().strip()
    if not terms or _CATCHALL_PROTECT.match(terms):
        return set()
    protected: set[str] = set()
    aliases = SETTING_ALIASES.get(game, {})
    for item in re.split(r"\s*,\s*|\s+(?:and|or)\s+", terms):
        cleaned = re.sub(r"^(?:the|my|your|personal)\s+|\s+settings?$", "", item.strip())
        if cleaned in aliases:
            protected.add(aliases[cleaned])
    for s in settings:
        label = s.exactLabel.lower()
        if (
            (len(label) >= 4 and re.search(rf"(?<!\w){re.escape(label)}(?!\w)", terms))
            or ("resolution" in terms and "resolution" in label)
            or ("aspect ratio" in terms and "aspect ratio" in label)
            or (re.search(r"anti[ -]?aliasing|\bmsaa\b", terms)
                and ("anti-aliasing" in label or s.key == "msaa"))
            or (re.search(r"\b(?:graphics|video) settings\b", terms) and s.tabId == "video")
            or (("aim feel" in terms or "feel of aiming" in terms or "aiming feels" in terms)
                and ("sensitivity" in label or s.controlType == "keybind" or ".crosshair." in s.id))
            or ("sensitivity" in terms and "sensitivity" in label)
            or (re.fullmatch(r"(?:my |the )?(?:global |dynamic )?shadows", terms)
                and "shadow" in label and ("global" not in terms or "global" in label)
                and ("dynamic" not in terms or "dynamic" in label))
            or ("crosshair" in terms and (s.tabId == "crosshair" or ".crosshair." in s.id))
            or (re.search(r"\baudio\b|\bsound settings\b", terms) and s.tabId == "audio")
            or (re.search(r"\bhud\b", terms) and (s.subtabId in {"hud", "hud_edge"} or "hud" in label))
            or (re.search(r"\b(?:controls|keybinds|key bindings)\b", terms)
                and (s.controlType == "keybind" or s.tabId in {"controls", "kbmouse"}
                     or "sensitivity" in label))
        ):
            protected.add(s.id)
    return protected


def protected_setting_spans(store, game: str, message: str) -> list[tuple[int, int, set[str]]]:
    settings = store.registry.settings(game)
    if quoted_as_example(message):
        return []
    spans: list[tuple[int, int, set[str]]] = []
    for match in _PROTECT.finditer(message):
        if match["keep"] is not None:
            ids = _matched_protected_ids(settings, game, match["keep"])
            if ids:
                spans.append((match.start(), match.end(), ids))
            continue
        if match["shadows"] is not None:
            ids = _matched_protected_ids(settings, game, match["shadows"])
            if ids:
                spans.append((match.start(), match.end(), ids))
            continue
        avoid = match["avoid"]
        avoid_start = match.start("avoid")
        if _CATCHALL_PROTECT.match(avoid.strip()):
            continue
        bounded = _END_PROTECTION.split(avoid, maxsplit=1)[0]
        # Only consume trailing list segments in an open-ended "don't change ..." phrase if they match settings.
        parts = list(re.finditer(r"[^,]+?(?=\s*,\s*|\s+(?:and|or)\s+|$)", bounded, re.I))
        ids: set[str] = set()
        consumed_end = avoid_start
        for part in parts:
            seg = part.group(0).strip()
            seg_ids = _matched_protected_ids(settings, game, seg)
            if seg_ids:
                ids.update(seg_ids)
                consumed_end = avoid_start + part.end()
            elif ids:
                break
        if ids:
            spans.append((match.start(), consumed_end, ids))
    return spans


def protected_setting_ids(store, game: str, message: str) -> set[str]:
    protected: set[str] = set()
    for _, _, ids in protected_setting_spans(store, game, message):
        protected.update(ids)
    return protected


def prepare_objective(store, profile, conn, game: str, message: str, scope_override: str | None):
    from .scope import classify_scope

    objective = interpret_objective(message)
    scope_plan = classify_scope(
        objective.text or message,
        detected_dims=objective.dimensions,
        has_saved_prefs=bool(profile.applicable_preferences(conn, game)),
        scope_override=scope_override,
    )
    if quoted_as_example(message):
        scope_plan = replace(scope_plan, scope="explain_only", auto_stage=False, max_recs=0, inferred_dimensions=[])
    elif re.search(r"\b(?:inspect|find something|show me where|help me understand)\b", message, re.I) and re.search(
        r"\b(?:without changing|don't change|do not change)\b", message, re.I
    ):
        scope_plan = replace(scope_plan, scope="explain_only", auto_stage=False, max_recs=0)
    active = objective
    if scope_plan.is_supplement:
        goals = profile.session_goals(conn, game)
        if goals:
            active = interpret_objective(goals[-1]["text"])
    if active.explicit and (graphics_scope(active.text) or active.strength in ("max_fps", "max_fidelity")):
        scope_plan = replace(
            scope_plan, setting_domain="graphics",
            inferred_dimensions=[d for d in active.dimensions if d in ("performance", "input_latency", "visual_quality", "visibility")],
        )
    scope_plan = replace(scope_plan, objective_strength=active.strength)
    if active.strength in ("max_fps", "max_fidelity") and scope_plan.scope == "category_optimization":
        scope_plan = replace(scope_plan, max_recs=20)
    # A fresh task starts from applicable preferences. The preceding objective remains active
    # for follow-ups until replaced or cleared.
    new_objective = objective.explicit and bool(scope_plan.inferred_dimensions) and not scope_plan.is_supplement
    weights = profile.dimension_weights(conn, game, include_objective=not new_objective)
    if new_objective:
        profile.prioritize_objective(weights, scope_plan.inferred_dimensions, "your request in this chat",
                                     takes_precedence=objective.strength in ("max_fps", "max_fidelity")
                                     or objective_takes_precedence(objective.text))
    if scope_plan.setting_domain == "graphics" and scope_plan.inferred_dimensions:
        relevant = scope_plan.inferred_dimensions
        weights = {d: w for d, w in weights.items() if d in relevant or w["weight"] < 0}
    protected = protected_setting_ids(store, game, message)
    if not new_objective:
        protected.update(profile.objective_protections(conn, game))
    return objective, scope_plan, weights, protected


def explicit_memory_clauses(message: str, game: str) -> list[dict]:
    """Persist only values and preferences that can be grounded directly in the user's words."""
    actions = {}
    if quoted_as_example(message):
        return []
    for clause in _SPLIT.split(message.replace("’", "'")):
        clause = re.sub(r"^\s*(?:and |also )+", "", clause, flags=re.I)
        leading_scope = re.match(r"^for (valorant|cs2),\s*(.*)", clause, re.I)
        evidence_clause = clause
        if leading_scope:
            clause = f"{leading_scope[2]} in {leading_scope[1]}"
        # A quoted or embedded request is insufficient evidence to save anything.
        if not re.match(r"^\s*(?:please\s+)?(?:remember|don['’]t forget|from now on|i always|always)\b", clause, re.I):
            continue
        if re.search(r"\b(?:might|maybe|not sure|considering)\b", clause, re.I):
            continue
        named_scope = re.findall(r"\b(?:in|for)\s+(valorant|cs2)\b", clause, re.I)
        if len(set(name.lower() for name in named_scope)) > 1:
            continue
        extracted = detect_explicit_memory(clause, game)
        style = re.fullmatch(
            r"(?:please )?remember(?: that)? i (?:prefer|use|like) (?:a |my )?"
            r"([a-z]+(?: [a-z]+){0,4}) crosshair(?: (?:in|for) (?:valorant|cs2))?",
            clause.strip(), re.I,
        )
        style_words = {"small", "large", "green", "red", "white", "cyan", "pink", "yellow", "blue",
                       "static", "dynamic", "black", "purple", "thin", "thick", "outlined", "dot"}
        if style and set(style[1].lower().split()) <= style_words:
            extracted = [{"kind": "fact", "factKey": "crosshair_style", "valueText": style[1].lower(),
                          "scope": "durable", "game": named_scope[0].lower() if named_scope else game,
                          "quote": clause[:180]}]
        statement = re.sub(r"^(?:please )?(?:remember(?: that)?|from now on)\s+", "", clause.strip(), flags=re.I)
        voice = re.fullmatch(
            r"i\s+(?:always\s+)?(?:use|prefer|keep)\s+"
            r"(push[ -]to[ -]talk|push[ -]to[ -]use mic|voice activation|open mic(?:rophone)?|automatic voice)"
            r"(?:\s+(?:in|for)\s+(valorant|cs2))?", statement, re.I,
        )
        if voice and not is_temporary_scope(clause):
            named_game = voice[2].lower() if voice[2] else game
            mode = "Push To Talk" if voice[1].lower().startswith("push") else (
                "Automatic" if named_game == "valorant" else "Open Microphone"
            )
            extracted = [{"kind": "fact", "factKey": "voice_activation", "valueText": mode,
                          "scope": "durable", "game": named_game, "quote": clause[:180]}]
        for action in extracted:
            if action["kind"] == "fact" and is_temporary_scope(clause):
                continue
            if action["kind"] == "preference":
                action["appliesToGame"] = named_scope[0].lower() if named_scope else None
            action["quote"] = evidence_clause.strip()[:180]
            key = (action.get("dimension") or action.get("factKey"), action.get("appliesToGame"), action["game"], action["scope"])
            actions[key] = action
    return list(actions.values())[:3]


def preference_removal(message: str) -> tuple[str, str | None] | None:
    """Recognize a narrowly phrased withdrawal of one remembered dimension."""
    match = re.fullmatch(
        r"\s*(?:actually[, ]+)?forget (?:what i said about|my (?:saved )?preference for) (.+?)[.!]?\s*",
        message, re.I,
    )
    if not match:
        return None
    topic = match[1]
    dimensions = detect_dimensions(topic)
    scope = re.findall(r"\b(?:in|for)\s+(valorant|cs2)\b", topic, re.I)
    if len(dimensions) != 1 or len(set(name.lower() for name in scope)) > 1:
        return None
    return dimensions[0], scope[0].lower() if scope else None
