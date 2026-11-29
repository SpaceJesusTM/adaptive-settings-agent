from dataclasses import replace

import pytest

from app.agent.fallback import fallback_turn
from app.agent.schemas import AssistantDraft, DraftRecommendation
from app.agent.validate import validate_draft
from app.domain.store import Change

from .conftest import FakeChatModel, set_condition, value_of
from .test_interpretation_exact import _turn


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
