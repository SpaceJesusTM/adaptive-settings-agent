"""Explicit keybind, crosshair and volume commands, and honest claims about what was staged (R1, B1)."""
from dataclasses import replace

import pytest

from .conftest import FakeChatModel, set_condition, value_of
from .test_interpretation_exact import _apply, _turn

DUCK, PING_KEY, SHOW_PING, VOLUME, COLOR = ("cs2.kbmouse.key_duck", "cs2.kbmouse.key_player_ping",
                                            "cs2.game.telemetry_ping", "cs2.audio.master_volume",
                                            "cs2.crosshair.xhair_color_hex")


@pytest.fixture
def adaptive(services, fake_model_holder, connected_ollama):
    set_condition(services, "adaptive", aiMode="local")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{"intent": "clarify", "reply": "Which keys?"}])
    return services


@pytest.mark.parametrize("message", [
    "Bind Duck to X and Player Ping to Z, crosshair cyan, Master Volume 70%",
    "Set Duck to X, set Player Ping to Z, set crosshair colour to cyan and set Master Volume to 70%.",
    "Rebind Duck to X and Player Ping to Z. Master Volume 70%. Crosshair color cyan.",
])
def test_exact_keybinds_stage_with_review_and_colour_gets_manual_path(client, adaptive, message):
    show_ping = value_of(adaptive, "cs2", SHOW_PING)["value"]
    result = _turn(client, "cs2", message)
    assert result["provenance"]["route"] == "rules_fast_path"
    assert {(r["settingId"], r["proposedValue"]) for r in result["recommendations"]} == {
        (DUCK, "X"), (PING_KEY, "Z"), (VOLUME, 0.7)}
    assert not result.get("clarifyingQuestion")
    assert "Crosshair / Scopes > Style Settings > Color" in result["reply"] and "#00FFFF" in result["reply"]
    assert value_of(adaptive, "cs2", DUCK)["value"] == "CTRL", "Chat must not commit bindings"
    _apply(client, result)
    assert value_of(adaptive, "cs2", DUCK)["value"] == "X"
    assert value_of(adaptive, "cs2", PING_KEY)["value"] == "Z"
    assert value_of(adaptive, "cs2", SHOW_PING)["value"] == show_ping


def test_colliding_key_is_explained_and_not_staged(client, adaptive):
    # In the default CS2 scenario C is already bound to Chat Wheel 1.
    result = _turn(client, "cs2", "Bind Duck to C and Player Ping to Z, Master Volume 70%")
    staged = {r["settingId"] for r in result["recommendations"]}
    assert staged == {PING_KEY, VOLUME}
    assert "C is already bound to" in result["reply"]
    assert result["clarifyingQuestion"] and "Duck" in result["clarifyingQuestion"]


def test_two_requested_keys_cannot_collide_with_each_other(client, adaptive):
    result = _turn(client, "cs2", "Bind Duck to X and Player Ping to X")
    assert result["recommendations"] == []
    assert "already bound" in result["reply"]


def test_model_cannot_substitute_show_ping_or_claim_unstaged_keybinds(client, services, fake_model_holder,
                                                                         connected_ollama):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="legacy")
    set_condition(services, "adaptive", aiMode="local")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "recommend",
        "reply": "I included your crouch and ping keybinds and carried over Show ping. Master Volume is staged at 70%.",
        "recommendations": [
            {"setting_id": SHOW_PING, "proposed_value": "Always", "why_for_goal": "Ping", "confidence": "high"},
            {"setting_id": DUCK, "proposed_value": "C", "why_for_goal": "Crouch", "confidence": "high"},
        ],
    }])
    result = _turn(client, "cs2", "What about my crosshair colour, keybinds like crouch and ping, and my volume? Carry those over.")
    assert result["recommendations"] == []
    reasons = {f["settingId"]: f["kind"] for f in result["filtered"]}
    assert reasons[SHOW_PING] == "lexical_substitute"
    assert "keybinds" not in result["reply"] and "Show ping" not in result["reply"]
    assert "staged at 70%" not in result["reply"]
