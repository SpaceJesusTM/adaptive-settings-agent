import pytest

from .conftest import set_condition, value_of
from .test_personalization_cross_game import record, run_chat


GAME = "cs2"
BASE = "/api/games/cs2"
DISCOVER = BASE + "/relevant-now"
SENS = "cs2.kbmouse.mouse_sensitivity"
MIC = "cs2.kbmouse.key_mic"
BUY = "cs2.kbmouse.key_buy_menu"


def card_for(response, setting):
    return next(c for c in response.json()["items"] if c["settingId"] == setting)


def active_ids(response):
    data = response.json()
    ids = {c["settingId"] for c in data["items"] if c["state"] in ("suggested", "changed")}
    assert len(ids) == data["activeCount"]
    return ids


def stage(client, card):
    response = client.post(DISCOVER + "/stage", json={"cardId": card["cardId"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_discover_sensitivity_stage_apply_undo_and_restage(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.general.sensitivity_aim", .4)])
    card = card_for(client.get(DISCOVER), SENS)
    proposal = stage(client, card)
    assert stage(client, card)["id"] == proposal["id"]
    assert proposal["items"][0]["proposedValue"] == 1.27
    assert value_of(services, GAME, SENS)["value"] == 1.25
    assert SENS not in active_ids(client.get(DISCOVER))
    assert SENS not in active_ids(client.post(DISCOVER + "/refresh"))

    item = proposal["items"][0]
    base = f"/api/proposals/{proposal['id']}"
    assert client.patch(base + f"/items/{item['id']}", json={"value": 1.31}).status_code == 200
    response = client.post(base + "/apply", json={"itemIds": [item["id"]], "idempotencyKey": "sens-apply"})
    assert response.status_code == 200, response.text
    assert value_of(services, GAME, SENS)["value"] == 1.31
    assert SENS not in active_ids(client.post(DISCOVER + "/refresh"))
    batch = client.get(BASE + "/history").json()[0]
    assert batch["entryType"] == "change_batch" and batch["sourceLabel"] == "Applied from Discover"
    assert batch["events"][0]["wasEditedByUser"]
    assert batch["discoverCard"]["cardId"] == card["cardId"]
    assert batch["undoable"]
    assert len(client.get(BASE + "/history").json()) == 1
    assert client.post(f"/api/history/{batch['batchId']}/undo", json={}).status_code == 200
    assert value_of(services, GAME, SENS)["value"] == 1.25
    assert SENS not in active_ids(client.post(DISCOVER + "/refresh"))
    restaged = client.post(f"/api/history/{batch['batchId']}/restage").json()
    assert restaged["proposal"]["items"][0]["proposedValue"] == 1.31


def test_discover_checked_history_is_idempotent_and_read_only(services, client):
    set_condition(services, "adaptive")
    sid = "cs2.audio.perspective_correction"
    record(services.store, "valorant", [("val.audio.enable_hrtf", "on")])
    card = card_for(client.get(DISCOVER), sid)
    assert card["kind"] == "inspect"
    check = {"checkId": card["cardId"]}
    assert sid not in active_ids(client.post(DISCOVER + "/check", json=check))
    assert sid not in active_ids(client.post(DISCOVER + "/check", json=check))
    assert sid not in active_ids(client.post(DISCOVER + "/refresh"))
    record(services.store, GAME, [(sid, "0")])
    history = client.get(BASE + "/history").json()
    inspections = [h for h in history if h["entryType"] == "discover_inspection"]
    assert len(inspections) == 1
    inspection = inspections[0]
    assert not inspection["undoable"] and inspection["events"] == []
    assert inspection["discoverCard"]["currentValue"] == "1"
    assert inspection["discoverCard"]["liveValue"] == "0"
    assert inspection["discoverCard"]["basedOn"] == card["basedOn"]
    assert client.post(f"/api/history/{inspection['batchId']}/restage").status_code == 404
    assert client.post(f"/api/history/{inspection['batchId']}/undo", json={}).status_code == 404
    assert value_of(services, GAME, sid)["value"] == "0"


def test_discover_inspects_unstaged_setting_after_objective_shift(services, client):
    game = "valorant"
    set_condition(services, "adaptive", aiMode="fallback", selectedGame=game)
    performance = run_chat(client, "Help me get smoother FPS and lower input lag.", game)["result"]
    staged = {r["settingId"] for r in performance["recommendations"]}
    assert "val.video.material_quality" in staged

    shifted = run_chat(client, "I normally prioritize FPS, but tonight I want the game to look nice.", game)["result"]
    assert shifted["goalDimensions"] == ["visual_quality"]
    view = client.get(f"/api/games/{game}/relevant-now").json()
    card = next(c for c in view["items"] if c["dimension"] == "visual_quality" and c["state"] == "suggested")
    assert card["settingId"] not in staged and card["kind"] == "inspect"
    checked = client.post(f"/api/games/{game}/relevant-now/check", json={"checkId": card["cardId"]})
    assert card["settingId"] not in active_ids(checked)


@pytest.mark.parametrize("channel", ["discover", "chat"])
def test_keybind_collision_requires_free_explicit_edit(services, client, channel):
    set_condition(services, "adaptive", aiMode="fallback", selectedGame=GAME)
    record(services.store, "valorant", [("val.controls.key_team_ptt", "B")])
    if channel == "discover":
        card = card_for(client.get(DISCOVER), MIC)
        assert "Buy Menu" in card["collisionReason"]
        proposal = stage(client, card)
    else:
        result = run_chat(client, "Stage my VALORANT push-to-talk key in CS2 for review.")["result"]
        assert result["stagedCount"] == 1
        proposal = client.get(f"/api/proposals/{result['stagedProposalId']}").json()
    assert proposal["items"][0]["proposedValue"] == "B"
    assert "Buy Menu" in proposal["items"][0]["collisionReason"]
    assert value_of(services, GAME, MIC)["value"] == "MOUSE4"
    iid = proposal["items"][0]["id"]
    path = f"/api/proposals/{proposal['id']}"
    assert client.post(path + "/apply", json={"itemIds": [iid]}).status_code == 409
    # The user can pick a different key in the draft. Unbinding never resolves the conflict.
    assert client.patch(path + f"/items/{iid}", json={"value": ""}).status_code == 200
    assert client.post(path + "/apply", json={"itemIds": [iid]}).status_code == 409
    assert client.patch(path + f"/items/{iid}", json={"value": "F10"}).status_code == 200
    assert client.post(path + "/apply", json={"itemIds": [iid]}).status_code == 200
    assert value_of(services, GAME, MIC)["value"] == "F10"
    assert value_of(services, GAME, BUY)["value"] == "B"


def test_discover_reject_unstage_and_new_evidence(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    sid = "val.general.sensitivity_aim"
    record(services.store, "valorant", [(sid, .4)])
    proposal = stage(client, card_for(client.get(DISCOVER), SENS))
    assert SENS not in active_ids(client.post(DISCOVER + "/refresh"))
    assert client.post(f"/api/proposals/{proposal['id']}/reject", json={"reason": "unstage"}).status_code == 200
    assert SENS in active_ids(client.get(DISCOVER))
    proposal = stage(client, card_for(client.get(DISCOVER), SENS))
    assert client.post(f"/api/proposals/{proposal['id']}/reject", json={}).status_code == 200
    assert SENS not in active_ids(client.post(DISCOVER + "/refresh"))
    record(services.store, "valorant", [(sid, .5)])
    assert client.get(DISCOVER).json()["updateAvailable"]
    fresh = client.post(DISCOVER + "/refresh")
    assert card_for(fresh, SENS)["targetValue"] == 1.59


def test_history_count_and_original_title_for_partial_apply(services, client):
    set_condition(services, "adaptive")
    proposal = services.proposals.create(
        GAME, source="rules", run_id=None, title="Comprehensive setup (2 changes)",
        items=[{"settingId": "cs2.video.vsync", "proposedValue": "0"},
               {"settingId": "cs2.video.msaa", "proposedValue": "2"}],
    )
    response = client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [proposal["items"][0]["id"]]})
    assert response.status_code == 200, response.text
    batch = client.get(BASE + "/history").json()[0]
    assert batch["label"] == "Comprehensive setup (1 applied)"
    assert batch["provenance"]["proposalTitle"] == "Comprehensive setup (2 changes)"
    assert batch["appliedCount"] == 1 and batch["originalProposalCount"] == 2


def test_discover_transfer_source_staleness_and_public_proposal_guard(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    sid = "val.general.sensitivity_aim"
    record(services.store, "valorant", [(sid, .4)])
    card = card_for(client.get(DISCOVER), SENS)
    unauthorized = client.post("/api/proposals", json={
        "game": GAME, "source": "rules", "title": "Unverified transfer",
        "items": [{"settingId": SENS, "proposedValue": 1.27}],
        "plan": {"transfers": {SENS: {"source": card["transferEvidence"]}}},
    })
    assert unauthorized.status_code == 422
    assert unauthorized.json()["error"] == "not_proposable"
    proposal = stage(client, card)
    record(services.store, "valorant", [(sid, .5)])
    refreshed = client.get(f"/api/proposals/{proposal['id']}").json()
    assert "source" in refreshed["items"][0]["unavailableReason"]
    apply = client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [proposal["items"][0]["id"]]})
    assert apply.status_code == 409
    assert value_of(services, GAME, SENS)["value"] == 1.25
