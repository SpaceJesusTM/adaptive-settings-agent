import time
from dataclasses import replace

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


@pytest.mark.parametrize("mode", ["legacy", "semantic"])
@pytest.mark.parametrize("state", ["pending", "empty", "partially_committed"])
@pytest.mark.parametrize("game", ["cs2", "valorant"])
def test_exact_target_status(client, services, fake_model_holder, connected_ollama, mode, state, game):
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode=mode)
    set_condition(services, "adaptive", aiMode="local")
    model = FakeChatModel(compose_payloads=[{"intent": "clarify", "reply": "Which values?"}])
    fake_model_holder["model"] = model
    if game == "cs2":
        rotation, telemetry, volume, hud = (
            "cs2.game.radar_rotating", "cs2.game.telemetry_ping", "cs2.audio.master_volume", "cs2.video.hud_edge_x",
        )
        initial = {rotation: "0", telemetry: "0", volume: 0.8, hud: 1.0}
        targets = {rotation: "1", telemetry: "2", volume: 0.4}
        rotation_command = "Enable rotating radar"
        telemetry_command = "set Show ping to Always"
        first = f"{rotation_command}, {telemetry_command}, and set Master Volume to 40%."
        message = ("I'd like Master Volume at 40%, rotating radar on, Show ping on Always, and the horizontal "
                   "HUD Edge Position at 0.85. Leave the rest alone, and please let me know which ones are set "
                   "and which need to be set.")
        manual = {hud: "0.85"}
        assert_save = "Select Done in HUD Edge Positions."
    else:
        rotation, telemetry, volume, zoom = (
            "val.general.rotate", "val.video.network_rtt", "val.audio.overall_volume", "val.general.minimap_zoom",
        )
        initial = {rotation: "rotate", telemetry: "hide", volume: 80, zoom: 0.9}
        targets = {rotation: "fixed", telemetry: "text"}
        rotation_command = "Switch minimap orientation to Fixed"
        telemetry_command = "set Network RTT to Text Only"
        first = f"{rotation_command} and {telemetry_command}."
        message = ("I would like minimap rotation as Fixed, Network RTT as Text Only, and "
                   "Overall Volume at 60 percent and Minimap Zoom at .7. Tell me which controls are already set "
                   "and which still need to be set.")
        manual = {volume: "60%", zoom: "0.7"}
        assert_save = None

    store = services.store
    store.manual_change(game, [Change(sid, value) for sid, value in initial.items()])
    conn = store.connect()
    try:
        services.profile.set_session_goal(conn, game, "Competitive graphics", ["performance"], "chat")
    finally:
        conn.close()
    committed = set()
    pending = set()
    prior_id = None
    if state == "pending":
        prior_id = _turn(client, game, first)["stagedProposalId"]
        pending = set(targets)
    elif state == "partially_committed":
        _apply(client, _turn(client, game, rotation_command))
        committed = {rotation}
        prior_id = _turn(client, game, telemetry_command)["stagedProposalId"]
        pending = {telemetry}
    before = {sid: value_of(services, game, sid) for sid in initial}
    result = _turn(client, game, message)
    reply = result["reply"]
    newly_staged = set(targets) - committed - pending
    assert result["provenance"]["route"] == "rules_fast_path" and not model.calls
    assert not result["goalChanged"] and not result["clarifyingQuestion"]
    assert {r["settingId"]: r["proposedValue"] for r in result["recommendations"]} == {
        sid: targets[sid] for sid in newly_staged
    }
    assert result.get("stagedCount", 0) == len(newly_staged)
    if prior_id:
        assert result.get("stagedProposalId") != prior_id
        prior = client.get(f"/api/proposals/{prior_id}").json()
        assert {item["settingId"] for item in prior["items"] if item["status"] == "pending"} == pending
    for sid, status in [(sid, "is already pending at") for sid in pending] + [
        (sid, "is already") for sid in committed
    ]:
        assert f"{store.require_setting(game, sid).exactLabel} {status}" in reply
    for sid in newly_staged:
        assert f"Prepared {store.require_setting(game, sid).exactLabel} at" in reply
    for sid, target in manual.items():
        setting = store.require_setting(game, sid)
        assert f"Open {setting.canonicalPath} and set {setting.exactLabel} to {target}." in reply
    if assert_save:
        assert assert_save in reply
    assert {sid: value_of(services, game, sid) for sid in initial} == before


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


def test_semantic_numeric_quote_binds_unit_and_sign(client, services, fake_model_holder, connected_ollama):
    from dataclasses import replace

    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"

    # Finding 2 reviewer input: value_quote="1" against "1%" must never stage 100% (1.0).
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "1",
        }],
    }])
    rejected = _turn(client, game, "I need Master Volume at 1%")
    assert rejected["recommendations"] == []
    assert rejected["intent"] == "clarify"

    # Independent paraphrase: sign or written percent unit must also stay bound.
    for msg in ("I need Master Volume at 1 percent", "I need Master Volume at -1%"):
        fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
            "action": "exact", "objective_clause": 0, "request_clause": 1,
            "actions": [{
                "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
                "setting_quote": "Master Volume", "value_quote": "1",
            }],
        }])
        res = _turn(client, game, msg)
        assert res["recommendations"] == []

    # Valid normalized quote matching 1% (0.01) still stages 0.01.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "0.01",
        }],
    }])
    valid = _turn(client, game, "I need Master Volume at 1%")
    assert [(r["settingId"], r["proposedValue"]) for r in valid["recommendations"]] == [("cs2.audio.master_volume", 0.01)]


def test_semantic_rejects_negated_and_contrasted_values(client, services, fake_model_holder, connected_ollama):
    from dataclasses import replace

    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"

    # Finding 3 reviewer input 1: negated value must produce no proposal.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "20%",
        }],
    }])
    neg = _turn(client, game, "I don't want Master Volume at 20%")
    assert neg["recommendations"] == []
    assert not neg.get("stagedProposalId")

    # Finding 3 reviewer input 2: contrasted value ("rather than 20%") must never stage 20%.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "20%",
        }],
    }])
    contrasted_bad = _turn(client, game, "I would like Master Volume at 40% rather than 20%")
    assert contrasted_bad["recommendations"] == []
    assert contrasted_bad["intent"] == "clarify" or contrasted_bad.get("clarifyingQuestion")

    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "40%",
        }],
    }])
    contrasted_ok = _turn(client, game, "I would like Master Volume at 40% rather than 20%")
    assert [(r["settingId"], r["proposedValue"]) for r in contrasted_ok["recommendations"]] == [("cs2.audio.master_volume", 0.4)]
    assert client.post(f"/api/proposals/{contrasted_ok['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent paraphrases: "should not be" and "instead of".
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "25%",
        }],
    }])
    paraphrase_neg = _turn(client, game, "Master Volume should not be 25%")
    assert paraphrase_neg["recommendations"] == []

    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "25%",
        }],
    }])
    paraphrase_contrast = _turn(client, game, "I need Master Volume at 55% instead of 25%")
    assert paraphrase_contrast["recommendations"] == []


def test_clause_bounded_exclusions_aliases_and_direct_conflict(client, services):
    set_condition(services, "adaptive", aiMode="fallback")

    # Finding 4 reviewer input 1: leading catch-all must not block mentioned setting.
    res1 = _turn(client, "cs2", "Without changing anything else, set Master Volume to 38%")
    assert [(r["settingId"], r["proposedValue"]) for r in res1["recommendations"]] == [("cs2.audio.master_volume", 0.38)]
    assert client.post(f"/api/proposals/{res1['stagedProposalId']}/reject", json={}).status_code == 200

    # Finding 4 reviewer input 2: alias exclusion conflicting with command must clarify, not stage.
    res2 = _turn(client, "cs2", "Set Master Volume to 40%; keep volume unchanged")
    assert res2["recommendations"] == []
    assert res2["intent"] == "clarify"
    assert res2.get("clarifyingQuestion")

    # Independent paraphrases: leading "Don't touch the rest" and VALORANT alias conflict.
    res3 = _turn(client, "cs2", "Don't touch the rest, set Master Volume to 44%")
    assert [(r["settingId"], r["proposedValue"]) for r in res3["recommendations"]] == [("cs2.audio.master_volume", 0.44)]

    res4 = _turn(client, "valorant", "Switch minimap orientation to Fixed; leave minimap unchanged")
    assert res4["recommendations"] == []
    assert res4["intent"] == "clarify"
    assert res4.get("clarifyingQuestion")


def test_partial_preservation_span_hands_off_unrecognized_text(client, services, fake_model_holder, connected_ollama):
    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"

    # Finding 6 reviewer input: must not take rules fast path; must hand off leftover "configure Wizard Mode".
    msg = "Set Master Volume to 36%; keep Show ping unchanged and configure Wizard Mode"
    assert exact_draft(services.store, game, msg) is None
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "clarify", "reply": "I couldn't find Wizard Mode.", "clarifying_question": "Which setting do you mean by Wizard Mode?",
    }])
    res = _turn(client, game, msg)
    assert res["provenance"]["source"] == "ai"
    assert res["provenance"]["modelCallCount"] >= 1
    assert [(r["settingId"], r["proposedValue"]) for r in res["recommendations"]] == [("cs2.audio.master_volume", 0.36)]
    assert "Wizard Mode" in (res.get("clarifyingQuestion") or "")
    assert client.post(f"/api/proposals/{res['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent paraphrase: "don't touch Show ping and tune Turbo Boost".
    msg2 = "Set Master Volume to 37%; don't touch Show ping and tune Turbo Boost"
    assert exact_draft(services.store, game, msg2) is None
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "clarify", "reply": "Which setting is Turbo Boost?",
    }])
    res2 = _turn(client, game, msg2)
    assert res2["provenance"]["modelCallCount"] >= 1
    assert [(r["settingId"], r["proposedValue"]) for r in res2["recommendations"]] == [("cs2.audio.master_volume", 0.37)]
    assert res2.get("clarifyingQuestion")


def test_mixed_exact_tracks_unresolved_clauses_in_semantic_and_legacy_modes(
    client, services, fake_model_holder, connected_ollama
):
    from dataclasses import replace

    set_condition(services, "adaptive", aiMode="local")
    game = "cs2"

    # Finding 7 semantic mode reviewer input: model omits Wizard Mode -> still clarify!
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="semantic")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "34%",
        }],
    }])
    sem1 = _turn(client, game, "Set Master Volume to 34%; set Wizard Mode to Blue")
    assert [(r["settingId"], r["proposedValue"]) for r in sem1["recommendations"]] == [("cs2.audio.master_volume", 0.34)]
    assert sem1.get("clarifyingQuestion")
    assert client.post(f"/api/proposals/{sem1['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent semantic paraphrase: model omits Mystery Toggle -> clarify.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "action": "exact", "objective_clause": 0, "request_clause": 1,
        "actions": [{
            "control_id": "cs2.audio.master_volume", "clause": 1, "operation": "set",
            "setting_quote": "Master Volume", "value_quote": "35%",
        }],
    }])
    sem2 = _turn(client, game, "Set Master Volume to 35%; switch Mystery Toggle to On")
    assert [(r["settingId"], r["proposedValue"]) for r in sem2["recommendations"]] == [("cs2.audio.master_volume", 0.35)]
    assert sem2.get("clarifyingQuestion")
    assert client.post(f"/api/proposals/{sem2['stagedProposalId']}/reject", json={}).status_code == 200

    # Finding 7 legacy mode reviewer input: model returns grounded Show ping -> Always; both must be staged.
    services.runner.settings = replace(services.runner.settings, agent_reasoning_mode="legacy")
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "recommend",
        "reply": "Prepared Show ping on Always.",
        "recommendations": [{
            "setting_id": "cs2.game.telemetry_ping",
            "proposed_value": "Always",
            "why_for_goal": "Requested by the player.",
            "confidence": "high",
        }],
    }])
    leg1 = _turn(client, game, "Set Master Volume to 33%; I'd like Show ping on Always")
    assert {r["settingId"]: r["proposedValue"] for r in leg1["recommendations"]} == {
        "cs2.audio.master_volume": 0.33,
        "cs2.game.telemetry_ping": "2",
    }
    assert not leg1.get("clarifyingQuestion")
    assert client.post(f"/api/proposals/{leg1['stagedProposalId']}/reject", json={}).status_code == 200

    # Independent legacy paraphrase: grounded ping merged while unresolved Wizard Mode still clarified.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "recommend",
        "reply": "Prepared Show ping on Always.",
        "recommendations": [{
            "setting_id": "cs2.game.telemetry_ping",
            "proposed_value": "2",
            "why_for_goal": "Requested by the player.",
            "confidence": "high",
        }],
    }])
    leg2 = _turn(client, game, "Set Master Volume to 31%; I want Show ping as Always; configure Wizard Mode")
    assert {r["settingId"]: r["proposedValue"] for r in leg2["recommendations"]} == {
        "cs2.audio.master_volume": 0.31,
        "cs2.game.telemetry_ping": "2",
    }
    assert leg2.get("clarifyingQuestion")
    assert "Wizard Mode" in leg2["clarifyingQuestion"]
