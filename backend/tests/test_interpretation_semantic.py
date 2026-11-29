"""Model-first interpretation must not re-ask facts the player already supplied."""
from dataclasses import replace

import pytest

from app.domain.store import Change
from .conftest import FakeChatModel, set_condition, value_of
from .test_interpretation_exact import _turn

VOLUME, PING, HUD, RADAR = ("cs2.audio.master_volume", "cs2.game.telemetry_ping", "cs2.video.hud_edge_x",
                            "cs2.game.radar_rotating")
CONVERSATIONAL = ("I'd like Master Volume at 37%. The horizontal HUD Edge Position should be 0.88. "
                  "Can you put Show ping on Always? Leave the rest alone.")


def _semantic(services, fake_model_holder, payload):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    services.store.manual_change("cs2", [Change(VOLUME, 0.8), Change(PING, "0"), Change(HUD, 1.0), Change(RADAR, "0")])
    fake_model_holder["model"] = model = FakeChatModel(compose_payloads=[payload])
    return model


def _action(control_id, clause, setting_quote, value_quote, operation="set"):
    return {"control_id": control_id, "clause": clause, "operation": operation,
            "setting_quote": setting_quote, "value_quote": value_quote}


def test_bound_actions_ignore_redundant_model_question(client, services, fake_model_holder, connected_ollama):
    model = _semantic(services, fake_model_holder, {
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "question": "Which value should I use for Master Volume?",
        "missing_information": ["Master Volume target"],
        "actions": [
            _action(VOLUME, 1, "Master Volume", "0.37"),
            _action(HUD, 2, "horizontal HUD Edge Position", "0.88"),
            _action(PING, 3, "Show ping", "Always"),
        ],
    })
    result = _turn(client, "cs2", CONVERSATIONAL)
    assert model.calls == ["compose"]
    assert result["provenance"]["route"] == "model_first"
    assert {(r["settingId"], r["proposedValue"]) for r in result["recommendations"]} == {(VOLUME, 0.37), (PING, "2")}
    assert not result.get("clarifyingQuestion"), result
    assert "0.88" in result["reply"] and "Done" in result["reply"]
    assert value_of(services, "cs2", VOLUME)["value"] == 0.8


def test_unbound_clause_still_asks(client, services, fake_model_holder, connected_ollama):
    _semantic(services, fake_model_holder, {
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "question": "Which value should the HUD Edge Position use?",
        "actions": [_action(VOLUME, 1, "Master Volume", "0.37")],
    })
    result = _turn(client, "cs2", "I'd like Master Volume at 37%. Also move the HUD edge a bit.")
    assert [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]] == [(VOLUME, 0.37)]
    assert result["clarifyingQuestion"]


def test_model_restore_of_last_change_binds_to_history(client, services, fake_model_holder, connected_ollama):
    _semantic(services, fake_model_holder, {
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [_action(VOLUME, 1, "volume", "", "restore")],
    })
    services.store.manual_change("cs2", [Change(VOLUME, 0.6)])
    result = _turn(client, "cs2", "Could you undo the last thing I did to the volume?")
    assert [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]] == [(VOLUME, 0.8)]


def test_toggle_words_bind_without_option_labels(client, services, fake_model_holder, connected_ollama):
    """Real-model regression: "turn on the rotating radar and make the master volume 40 percent" was re-asked."""
    _semantic(services, fake_model_holder, {
        "action": "exact", "objective_clause": 0, "request_clause": 2,
        "actions": [_action(RADAR, 2, "rotating radar", "on"), _action(VOLUME, 2, "master volume", "40 percent")],
    })
    result = _turn(client, "cs2", "Without changing anything else, turn on the rotating radar and make the master volume 40 percent.")
    assert {(r["settingId"], r["proposedValue"]) for r in result["recommendations"]} == {(RADAR, "1"), (VOLUME, 0.4)}
    assert not result.get("clarifyingQuestion")


def test_off_topic_request_never_stages_model_inferred_goal(client, services, fake_model_holder, connected_ollama):
    """Real-model regression: a gaming-chair question was read as a comfort goal and staged keybind modes."""
    model = _semantic(services, fake_model_holder, {
        "action": "recommend", "objective_clause": 1, "request_clause": 1, "dimensions": ["comfort"],
    })
    model.compose_payloads.append({"intent": "other", "reply": "I can only help with in-game settings."})
    result = _turn(client, "cs2", "Can you recommend a good gaming chair?")
    assert result["recommendations"] == [] and not result.get("stagedProposalId")


@pytest.mark.parametrize("mode", ["legacy", "semantic"])
def test_legacy_and_semantic_preservation_requests_bind_model_values(client, services, fake_model_holder, connected_ollama, mode):
    """Legacy used to filter every value of an exact request that also said to leave the rest alone."""
    _semantic(services, fake_model_holder, {
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [
            _action(VOLUME, 1, "Master Volume", "37%"),
            _action(HUD, 2, "horizontal HUD Edge Position", "0.88"),
            _action(PING, 3, "Show ping", "Always"),
        ],
    } if mode == "semantic" else {
        "intent": "recommend", "reply": "I have staged the changes for Master Volume, HUD and Show ping.",
        "recommendations": [
            {"setting_id": VOLUME, "proposed_value": "37%", "why_for_goal": "Requested", "confidence": "high"},
            {"setting_id": HUD, "proposed_value": "0.88", "why_for_goal": "Requested", "confidence": "high"},
            {"setting_id": PING, "proposed_value": "Always", "why_for_goal": "Requested", "confidence": "high"},
        ],
    })
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode=mode)
    result = _turn(client, "cs2", CONVERSATIONAL)
    assert {(r["settingId"], r["proposedValue"]) for r in result["recommendations"]} == {(VOLUME, 0.37), (PING, "2")}
    assert "0.88" in result["reply"] and "Done" in result["reply"]


def test_false_staging_claim_is_removed_when_nothing_validates(client, services, fake_model_holder, connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="legacy")
    set_condition(services, "adaptive", aiMode="local")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "recommend", "reply": "I have staged Master Volume at 37%. Review it in Changes.",
        "recommendations": [{"setting_id": "cs2.video.resolution", "proposed_value": "1280x720", "why_for_goal": "x", "confidence": "high"}],
    }])
    result = _turn(client, "cs2", "What does Master Volume do?")
    assert result["recommendations"] == []
    assert "staged Master Volume" not in result["reply"]
