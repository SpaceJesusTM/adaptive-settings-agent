import time

import pytest

from app.agent.exact import exact_draft
from app.domain.store import Change
from .conftest import FakeChatModel, set_condition, value_of


def _turn(client, game, message):
    response = client.post("/api/chat", json={"game": game, "message": message})
    assert response.status_code == 202
    for _ in range(200):
        run = client.get(f"/api/chat/runs/{response.json()['runId']}").json()
        if run["status"] != "running":
            assert run["result"], run
            return run["result"]
        time.sleep(0.01)
    pytest.fail("Chat run did not finish")


def _apply(client, result):
    pid = result["stagedProposalId"]
    proposal = client.get(f"/api/proposals/{pid}").json()
    applied = client.post(f"/api/proposals/{pid}/apply", json={"itemIds": [i["id"] for i in proposal["items"]]})
    assert applied.status_code == 200, applied.text
    return applied.json()["batch"]


def test_numbered_cs2_commands_manual_hud_and_targeted_restore(client, services):
    set_condition(services, "adaptive", aiMode="fallback")
    game = "cs2"
    volume = "cs2.audio.master_volume"
    ping = "cs2.game.telemetry_ping"
    hud = services.store.registry.setting(game, "cs2.video.hud_edge_x")
    services.store.manual_change(game, [Change(volume, 0.73)])
    conn = services.store.connect()
    try:
        services.profile.set_session_goal(conn, game, "Competitive graphics", ["performance"], "chat")
    finally:
        conn.close()
    draft = _turn(client, game, "Leave the rest alone. (1) Turn on radar is rotating (2) Set Show ping as Always; "
                  "(3) put volume at 42 percent, then (4) set horizontal HUD edge to .87.")
    assert draft["provenance"]["source"] == "rules"
    assert {r["settingId"]: r["proposedValue"] for r in draft["recommendations"]} == {volume: 0.42, ping: "2"}
    assert "already Yes" in draft["reply"]
    assert hud.canonicalPath in draft["reply"] and "0.87" in draft["reply"] and "Done" in draft["reply"]
    assert value_of(services, game, volume)["value"] == 0.73
    assert {e["settingId"] for e in _apply(client, draft)["events"]} == {volume, ping}
    assert value_of(services, game, volume)["value"] == 0.42

    restored = _turn(client, game, "Put my volume back where it was before those edits. Don't touch anything else.")
    assert restored["provenance"]["source"] == "rules"
    assert [(r["settingId"], r["proposedValue"]) for r in restored["recommendations"]] == [(volume, 0.73)]
    assert value_of(services, game, volume)["value"] == 0.42
    assert [e["settingId"] for e in _apply(client, restored)["events"]] == [volume]
    assert value_of(services, game, volume)["value"] == 0.73
    assert value_of(services, game, ping)["value"] == "2"


def test_valorant_clarifies_one_item_and_reports_manual_values(client, services):
    set_condition(services, "adaptive", aiMode="fallback")
    game = "valorant"
    result = _turn(client, game, "Switch minimap orientation to Fixed instead of Rotate, "
                   "show Network RTT as enormous; adjust Overall Volume to 61%; set Minimap Zoom at 0.8. "
                   "Keep all other settings as they are.")
    assert [r["settingId"] for r in result["recommendations"]] == ["val.general.rotate"]
    assert "'enormous' is not a valid option for Network RTT" in result["reply"]
    assert "Overall Volume to 61%" in result["reply"]
    assert "Minimap Zoom to 0.8" in result["reply"]

    volume = "val.audio.overall_volume"
    services.store.manual_change(game, [Change(volume, 63)])
    services.store.manual_change(game, [Change(volume, 36)])
    restore = _turn(client, game, "Leave the rest. Revert Overall Volume to its previous value.")
    assert restore["recommendations"] == []
    assert "Overall Volume to 63%" in restore["reply"]
    assert value_of(services, game, volume)["value"] == 36


def test_conflict_and_missing_history_keep_independent_commands(services):
    store = services.store
    game = "cs2"
    missing = exact_draft(store, game, "Restore Master Volume to its previous value; set Show ping to Always.")
    assert "could not verify an earlier value" in missing.reply
    assert [r.setting_id for r in missing.recommendations] == ["cs2.game.telemetry_ping"]
    conflict = exact_draft(store, game, "Restore Master Volume to its previous value, set Master Volume to 45%, "
                           "and change Show ping to Always.")
    assert "both a restore and a new value" in conflict.reply
    assert [r.setting_id for r in conflict.recommendations] == ["cs2.game.telemetry_ping"]
    conflict = exact_draft(store, game, "Set Master Volume to 40% then set Master Volume to 45%.")
    assert "different values" in conflict.reply
    assert conflict.recommendations == []


def test_exact_commands_keep_current_and_saved_protections(services):
    store = services.store
    game = "cs2"
    store.set_flag("locks", game, "cs2.audio.master_volume", True)
    conn = store.connect()
    try:
        services.profile.set_session_goal(conn, game, "Keep ping unchanged", ["focus"], "chat",
                                          {"cs2.game.telemetry_ping"})
    finally:
        conn.close()
    result = exact_draft(store, game, "Set Master Volume to 53% and set Show ping to Always.")
    assert result.recommendations == []
    assert "locked" in result.reply and "protected" in result.reply


def test_unknown_clause_reaches_model_or_labelled_fallback(client, services, fake_model_holder, connected_ollama):
    game = "cs2"
    message = "Set Master Volume to 33%; configure my streaming overlay."
    assert exact_draft(services.store, game, message) is None
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{"intent": "clarify", "reply": "Which overlay?"}])
    set_condition(services, "adaptive", aiMode="local")
    local = _turn(client, game, message)
    assert local["provenance"]["source"] == "ai", local["provenance"]
    assert fake_model_holder["model"].calls
    assert [r["settingId"] for r in local["recommendations"]] == ["cs2.audio.master_volume"]
    assert local["clarifyingQuestion"] == "Which overlay?"
    assert client.post(f"/api/proposals/{local['stagedProposalId']}/reject", json={}).status_code == 200
    set_condition(services, "adaptive", aiMode="fallback")
    result = _turn(client, game, message)
    assert result["provenance"]["source"] == "fallback"
    assert "could not interpret" in result["reply"]
    assert [r["settingId"] for r in result["recommendations"]] == ["cs2.audio.master_volume"]
