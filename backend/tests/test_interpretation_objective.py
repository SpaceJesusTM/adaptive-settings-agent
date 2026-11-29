from dataclasses import replace

import pytest

from app.agent.fallback import fallback_turn
from app.agent.schemas import AssistantDraft, DraftRecommendation
from app.agent.validate import validate_draft
from app.domain.store import Change

from .conftest import FakeChatModel, set_condition, value_of
from .test_interpretation_exact import _turn


@pytest.mark.parametrize("mode", ["legacy", "semantic", "fallback"])
@pytest.mark.parametrize(
    ("game", "prefix", "sync_on", "sync_off", "reflex_boost"),
    [("cs2", "cs2", "1", "0", "2"), ("valorant", "val", "on", "off", "on_boost")],
)
def test_maximum_fps_removes_vsync_cap_without_adding_reflex(
    client, services, fake_model_holder, connected_ollama, mode, game, prefix, sync_on, sync_off, reflex_boost,
):
    services.runner.settings = replace(
        services.runner.settings, agent_reasoning_mode="legacy" if mode == "fallback" else mode,
    )
    set_condition(services, "adaptive", aiMode="fallback" if mode == "fallback" else "local")
    sync, reflex = f"{prefix}.video.vsync", f"{prefix}.video.nvidia_reflex"
    services.store.manual_change(game, [Change(sync, sync_on)])
    if mode == "semantic":
        output = {"action": "recommend", "objective_clause": 1, "request_clause": 1,
                  "dimensions": ["performance"], "strength": "max_fps", "scope": "graphics"}
    else:
        output = {"intent": "recommend", "reply": "I recommend enabling NVIDIA Reflex for higher FPS.",
                  "recommendations": [{"setting_id": reflex, "proposed_value": reflex_boost,
                                       "why_for_goal": "Reduce input latency.", "confidence": "medium"}]}
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[output])
    before = value_of(services, game, sync)
    result = _turn(client, game, "I only care about the maximum possible FPS, visuals don't matter.")
    assert result["plan"]["objectiveStrength"] == "max_fps"
    recs = {r["settingId"]: r for r in result["recommendations"]}
    assert recs[sync]["proposedValue"] == sync_off
    assert "refresh-rate limit" in recs[sync]["whyForGoal"]
    assert reflex not in recs
    if mode != "fallback":
        assert "refresh-rate limit" in result["reply"]
        assert "Reflex" not in result["reply"]
    draft = client.get(f"/api/proposals/{result['stagedProposalId']}").json()
    assert any(item["settingId"] == sync and item["effectiveValue"] == sync_off for item in draft["items"])
    assert value_of(services, game, sync) == before


@pytest.mark.parametrize(
    ("game", "setting_id", "high", "moderate", "lowest"),
    [
        ("cs2", "cs2.video.particle_detail", "3", "1", "0"),
        ("valorant", "val.video.material_quality", "high", "med", "low"),
    ],
)
def test_ordinary_and_extreme_goals_choose_different_targets(services, game, setting_id, high, moderate, lowest):
    store = services.store
    profile = services.profile
    store.manual_change(game, [Change(setting_id, high)])
    _, ordinary, normal_audit = fallback_turn(store, profile, game, "Help improve frame pacing in my graphics settings.", {})
    _, extreme, extreme_audit = fallback_turn(store, profile, game,
        "For tonight, maximize FPS in the graphics options. I'm willing to sacrifice visual fidelity.", {})
    assert (ordinary.objective_strength, extreme.objective_strength) == ("ordinary", "max_fps")
    normal_targets = {row["settingId"]: row["targetValue"] for row in normal_audit["candidates"]}
    extreme_targets = {row["settingId"]: row["targetValue"] for row in extreme_audit["candidates"]}
    assert normal_targets[setting_id] == moderate
    assert extreme_targets[setting_id] == lowest

    store.manual_change(game, [Change(row["settingId"], row["targetValue"]) for row in extreme_audit["candidates"]])
    draft, _, aligned = fallback_turn(store, profile, game, "Maximize FPS in graphics settings, even at the expense of fidelity.", {})
    assert not draft.recommendations
    assert aligned["alreadyAlignedCount"]
    draft, fidelity, fidelity_audit = fallback_turn(store, profile, game,
        "Actually, maximize visual fidelity in graphics settings even at the expense of FPS.", {})
    assert fidelity.objective_strength == "max_fidelity"
    assert {row["settingId"]: row["targetValue"] for row in fidelity_audit["candidates"]}[setting_id] == high


@pytest.mark.parametrize(
    ("game", "protected_id", "outside_id", "outside_value"),
    [
        ("cs2", "cs2.video.msaa", "cs2.game.telemetry_ping", "2"),
        ("valorant", "val.video.anti_aliasing", "val.video.network_rtt", "text"),
    ],
)
def test_competitive_graphics_scope_and_explicit_protections(services, game, protected_id, outside_id, outside_value):
    store = services.store
    if game == "cs2":
        store.manual_change(game, [Change("cs2.video.boost_player_contrast", "1"), Change("cs2.video.dynamic_shadows", "1")])
    protection = store.registry.setting(game, protected_id).exactLabel
    message = f"Improve graphics and frame pacing for smoother FPS and visibility. Keep {protection} unchanged."
    draft, scope, audit = fallback_turn(store, services.profile, game, message, {})
    assert scope.objective_strength == "competitive" and scope.setting_domain == "graphics"
    assert draft.recommendations
    assert protected_id not in {r.setting_id for r in draft.recommendations}
    assert all(store.registry.setting(game, r.setting_id).tabId == "video" for r in draft.recommendations)
    if game == "cs2":
        assert {"cs2.video.boost_player_contrast", "cs2.video.dynamic_shadows"} <= {
            r["settingId"] for r in audit["tradeoffRetainedItems"]
        }
    result = validate_draft(store, game, AssistantDraft(intent="recommend", reply="",
        recommendations=[DraftRecommendation(setting_id=outside_id, proposed_value=outside_value,
                                             why_for_goal="Test proposed by model", confidence="high")]),
        source="ai", scope_plan=scope, message=message)
    assert not result["recommendations"]
    assert result["filtered"][0]["kind"] == "outside_requested_scope"


def test_temporary_goal_correction_and_balanced_scope(client, services):
    set_condition(services, "adaptive", aiMode="fallback")
    game = "cs2"
    mixed = _turn(client, game, "Balance FPS and visual quality in the graphics settings for tonight.")
    assert mixed["plan"]["objectiveStrength"] == "balanced"
    revised = _turn(client, game, "Actually, prioritize maximum FPS instead, but leave resolution unchanged.")
    assert revised["plan"]["objectiveStrength"] == "max_fps"
    assert revised["goalDimensions"] == ["performance"]
    assert not revised["preferenceSuggestions"] and not revised["explicitMemoryActions"]
    conn = services.store.connect()
    try:
        assert not services.profile.applicable_preferences(conn, game)
        assert services.profile.session_goals(conn, game)[0]["dimensions"] == ["performance"]
    finally:
        conn.close()


def test_semantic_binds_exact_quotes_and_rejects_extra_changes(client, services, fake_model_holder, connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [
            {"control_id": "cs2.audio.master_volume", "clause": 2, "operation": "set",
             "setting_quote": "Master Volume", "value_quote": "0.47"},
            {"control_id": "cs2.video.hud_edge_x", "clause": 1, "operation": "set",
             "setting_quote": "Horizontal Adjustment", "value_quote": "0.82"},
            {"control_id": "cs2.game.telemetry_ping", "clause": 2, "operation": "set",
             "setting_quote": "HUD Edge Position", "value_quote": "0.82"},
            {"control_id": "val.video.network_rtt", "clause": 1, "operation": "set",
             "setting_quote": "Master Volume", "value_quote": "47%"},
        ],
    }])
    before = value_of(services, game, "cs2.audio.master_volume")
    result = _turn(client, game, "I'd like Master Volume at 47%. The horizontal HUD Edge Position should be 0.82. Leave the rest alone.")
    assert result["provenance"]["route"] == "model_first"
    assert result["provenance"]["modelCallCount"] == 1
    assert [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]] == [("cs2.audio.master_volume", 0.47)]
    assert "0.82" in result["reply"] and "Done" in result["reply"]
    assert value_of(services, game, "cs2.audio.master_volume") == before


def test_semantic_model_error_is_labelled(client, services, fake_model_holder, connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=["not valid JSON"])
    result = _turn(client, "valorant", "Can you help me make my graphics look a little better?")
    assert result["provenance"]["route"] == "rules_fallback_after_model_error"
    assert result["provenance"]["modelCallCount"] == 1


def test_temporary_memory_phrases_use_session_scope(client, services):
    from app.agent.objective import explicit_memory_clauses, interpret_objective, objective_takes_precedence

    set_condition(services, "adaptive", aiMode="fallback")
    game = "cs2"

    # Finding 1 reviewer input: "for this match" must save as session scope, not durable.
    res = _turn(client, game, "Remember that I prioritize FPS for this match")
    assert res["explicitMemoryActions"]
    assert res["explicitMemoryActions"][0]["scope"] == "session"
    conn = services.store.connect()
    try:
        prefs = services.profile.preferences(conn)
        assert len(prefs) == 1
        assert prefs[0]["dimension"] == "performance"
        assert prefs[0]["scope"] == "session"
    finally:
        conn.close()

    # Independent paraphrases: "for this game" and end-time phrase "until the end of tonight".
    for phrase in (
        "Remember that I prioritize visibility for this game",
        "Remember that I prioritize input latency until the end of tonight",
    ):
        actions = explicit_memory_clauses(phrase, game)
        assert actions and actions[0]["scope"] == "session", phrase
        assert objective_takes_precedence(phrase), phrase
        assert interpret_objective(phrase).explicit, phrase

    # Durable phrasing still saves as durable.
    durable = explicit_memory_clauses("Remember that I always prioritize visibility", game)
    assert durable and durable[0]["scope"] == "durable"


def test_semantic_merge_preserves_grounded_visibility_dimension(client, services, fake_model_holder, connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"
    services.store.manual_change(game, [
        Change("cs2.video.boost_player_contrast", "1"),
        Change("cs2.video.dynamic_shadows", "1"),
    ])

    # Finding 5 reviewer input: model returns only performance, but user explicitly asked for visibility.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "recommend", "objective_clause": 1, "request_clause": 1,
        "dimensions": ["performance"], "scope": "graphics",
    }])
    res = _turn(client, game, "Improve frame pacing and visibility in the graphics settings")
    proposed_ids = {r["settingId"] for r in res["recommendations"]}
    assert "cs2.video.boost_player_contrast" not in proposed_ids
    assert "cs2.video.dynamic_shadows" not in proposed_ids
    assert "visibility" in res["goalDimensions"]
    assert res["plan"]["objectiveStrength"] == "competitive"
    if res.get("stagedProposalId"):
        assert client.post(f"/api/proposals/{res['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent paraphrase: "see enemies" grounds visibility even if model omits it.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "recommend", "objective_clause": 1, "request_clause": 1,
        "dimensions": ["performance"], "scope": "graphics",
    }])
    res2 = _turn(client, game, "Optimize graphics for smoother FPS so I can see enemies clearly")
    proposed_ids2 = {r["settingId"] for r in res2["recommendations"]}
    assert "cs2.video.boost_player_contrast" not in proposed_ids2
    assert "cs2.video.dynamic_shadows" not in proposed_ids2
    assert "visibility" in res2["goalDimensions"]


def test_extreme_fps_superlatives_stage_lowest_targets(client, services, fake_model_holder, connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"
    services.store.manual_change(game, [Change("cs2.video.particle_detail", "3")])

    # Finding 8 reviewer input: superlatives must ground max_fps even when model returns ordinary.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "recommend", "objective_clause": 1, "request_clause": 2,
        "dimensions": ["performance"], "strength": "ordinary", "scope": "graphics",
    }])
    res = _turn(client, game, "I want the fastest frame rate possible; configure graphics to get every last frame")
    assert res["plan"]["objectiveStrength"] == "max_fps"
    targets = {r["settingId"]: r["proposedValue"] for r in res["recommendations"]}
    assert targets["cs2.video.particle_detail"] == "0"
    if res.get("stagedProposalId"):
        assert client.post(f"/api/proposals/{res['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent paraphrase: "maximum fps" + "as high as possible".
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "recommend", "objective_clause": 1, "request_clause": 1,
        "dimensions": ["performance"], "strength": "ordinary", "scope": "graphics",
    }])
    res2 = _turn(client, game, "Configure graphics to push maximum FPS as high as possible")
    assert res2["plan"]["objectiveStrength"] == "max_fps"
    targets2 = {r["settingId"]: r["proposedValue"] for r in res2["recommendations"]}
    assert targets2["cs2.video.particle_detail"] == "0"


def test_preservation_lists_never_widen_graphics_scope(services):
    from app.agent.objective import protected_setting_ids
    from app.agent.scope import graphics_scope

    store, profile = services.store, services.profile
    game = "cs2"

    # Finding 9 reviewer input: preservation list must not widen domain to "all" or propose Game -> Show FPS.
    msg = "Optimize graphics for frame pacing without changing audio and HUD"
    assert graphics_scope(msg)
    draft, scope, _ = fallback_turn(store, profile, game, msg, {})
    assert scope.setting_domain == "graphics"
    assert draft.recommendations
    assert all(store.registry.setting(game, r.setting_id).tabId == "video" for r in draft.recommendations)
    assert all(not r.setting_id.startswith("cs2.game.") for r in draft.recommendations)

    # Independent paraphrase: preservation list with controls, radar, and audio keeps graphics domain.
    msg2 = "Improve rendering frame pacing without touching controls, radar, and audio"
    assert graphics_scope(msg2)
    draft2, scope2, _ = fallback_turn(store, profile, game, msg2, {})
    assert scope2.setting_domain == "graphics"
    assert all(store.registry.setting(game, r.setting_id).tabId == "video" for r in draft2.recommendations)

    # Real B2 study instruction suffix: keeps Video-only scope and protects all named categories.
    b2_msg = (
        "Imagine you are playing competitively and want the highest practical frame rate and responsive gameplay "
        "while keeping enemies clearly visible. Configure the graphics and frame-pacing settings accordingly, "
        "but keep your personal controls, crosshair, audio settings, resolution and aspect ratio unchanged."
    )
    assert graphics_scope(b2_msg)
    draft_b2, scope_b2, _ = fallback_turn(store, profile, game, b2_msg, {})
    assert scope_b2.setting_domain == "graphics"
    assert scope_b2.objective_strength == "competitive"
    assert draft_b2.recommendations
    assert all(store.registry.setting(game, r.setting_id).tabId == "video" for r in draft_b2.recommendations)
    prot = protected_setting_ids(store, game, b2_msg)
    assert {"cs2.video.resolution", "cs2.video.aspect_ratio", "cs2.audio.master_volume", "cs2.kbmouse.mouse_sensitivity"} <= prot
    assert any(sid.startswith("cs2.crosshair.") for sid in prot)
    assert any(store.registry.setting(game, sid).controlType == "keybind" for sid in prot)
