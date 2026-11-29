"""Exact-task status follow-ups read committed values and live drafts (R1 participant run, B3)."""
import json
from dataclasses import replace

import pytest

from app.config import PROJECT_ROOT
from app.domain.store import Change
from .conftest import FakeChatModel, set_condition, value_of
from .test_interpretation_exact import _apply, _turn

PROTOCOL = json.loads((PROJECT_ROOT / "data" / "study" / "protocol_v1.json").read_text(encoding="utf-8"))
INSTRUCTIONS = {t["taskId"]: t["instruction"] for t in PROTOCOL["tasks"]}
CS2 = {"cs2.game.radar_rotating": "0", "cs2.game.telemetry_ping": "0", "cs2.audio.master_volume": 0.8, "cs2.video.hud_edge_x": 1.0}
VALORANT = {"val.general.rotate": "rotate", "val.video.network_rtt": "hide", "val.audio.overall_volume": 80,
            "val.general.minimap_zoom": 0.9}
FOLLOW_UPS = [
    "Which of those four are done now, and which are still left?",
    "Which of the requested changes are done now?",
    "Are the proposed settings applied?",
    "Are they all set now?",
    "What's still left to do from my request?",
]


def _setup(services, fake_model_holder, game, mode="legacy"):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode=mode)
    set_condition(services, "adaptive", aiMode="local")
    services.store.manual_change(game, [Change(sid, v) for sid, v in (CS2 if game == "cs2" else VALORANT).items()])
    # A model answer would be stale; it must not be consulted for status.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[
        {"intent": "explain", "reply": "Radar, Show ping and Master Volume are still pending, not applied."}] * 3)


@pytest.mark.parametrize("mode", ["legacy", "semantic"])
@pytest.mark.parametrize("game, task", [("cs2", "B3"), ("valorant", "A3")])
def test_verbatim_protocol_instruction_needs_no_clarification(client, services, fake_model_holder, connected_ollama,
                                                               mode, game, task):
    _setup(services, fake_model_holder, game, mode)
    result = _turn(client, game, INSTRUCTIONS[task])
    assert result["provenance"]["route"] == "rules_fast_path"
    assert not result.get("clarifyingQuestion"), result["clarifyingQuestion"]
    assert "clarify" not in result["reply"].lower()
    staged = {r["settingId"]: r["proposedValue"] for r in result["recommendations"]}
    if game == "cs2":
        assert staged == {"cs2.game.radar_rotating": "1", "cs2.game.telemetry_ping": "2", "cs2.audio.master_volume": 0.4}
        assert "0.85" in result["reply"] and "Done" in result["reply"]
    else:
        assert staged == {"val.general.rotate": "fixed", "val.video.network_rtt": "text"}
        assert "60%" in result["reply"] and "0.7" in result["reply"]


@pytest.mark.parametrize("follow_up", FOLLOW_UPS)
def test_status_after_apply_reports_committed_values(client, services, fake_model_holder, connected_ollama, follow_up):
    _setup(services, fake_model_holder, "cs2")
    first = _turn(client, "cs2", INSTRUCTIONS["B3"])
    _apply(client, first)
    status = _turn(client, "cs2", follow_up)
    assert status["provenance"]["route"] == "rules_fast_path"
    assert status["recommendations"] == []
    reply = status["reply"]
    assert "Done: Radar Is Rotating Yes, Show ping Always, Master Volume 40%" in reply
    assert "pending" not in reply.lower() and "Waiting in Changes" not in reply
    assert "Horizontal Adjustment" in reply and "0.85" in reply and "Done" in reply.split("Still to do:")[1]

    services.store.manual_change("cs2", [Change("cs2.video.hud_edge_x", 0.85)])
    final = _turn(client, "cs2", follow_up)
    assert "All requested values are now set." in final["reply"] and "Still to do" not in final["reply"]


def test_status_distinguishes_pending_applied_and_partially_applied(client, services, fake_model_holder, connected_ollama):
    _setup(services, fake_model_holder, "cs2", "semantic")
    first = _turn(client, "cs2", INSTRUCTIONS["B3"])
    proposal = client.get(f"/api/proposals/{first['stagedProposalId']}").json()
    volume = next(i for i in proposal["items"] if i["settingId"] == "cs2.audio.master_volume")
    assert client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [volume["id"]]}).status_code == 200
    reply = _turn(client, "cs2", FOLLOW_UPS[0])["reply"]
    assert "Done: Master Volume 40%." in reply
    assert "Waiting in Changes until you select Apply: Radar Is Rotating Yes, Show ping Always." in reply
    assert value_of(services, "cs2", "cs2.game.radar_rotating")["value"] == "0"


def test_status_question_without_prior_exact_request_is_not_intercepted(client, services, fake_model_holder, connected_ollama):
    _setup(services, fake_model_holder, "cs2")
    result = _turn(client, "cs2", FOLLOW_UPS[0])
    assert result["provenance"]["route"] != "rules_fast_path"
