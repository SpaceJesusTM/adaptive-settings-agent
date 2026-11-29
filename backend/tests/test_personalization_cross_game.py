from contextlib import closing
import json
from pathlib import Path
import time

import pytest

from app.domain.cross_game import compare_cross_game, cross_game_evidence
from app.domain.scenarios import reset
from app.domain.store import Change
from .conftest import FakeChatModel, set_condition, value_of


WALKTHROUGH = json.loads(
    (Path(__file__).parent / "fixtures/personalization/walkthrough.json").read_text()
)["events"]
BROAD = [
    "Based on how I configured VALORANT, help me configure CS2 to suit my preferences.",
    "Use my VALORANT setup as a starting point for tuning CS2.",
    "Adapt my settings for CS2 using the choices I made in VALORANT.",
]


def record(store, game, changes):
    for sid, value in changes:
        store.manual_change(game, [Change(sid, value)])


def compare(services, query=BROAD[0], game="cs2"):
    with closing(services.store.connect()) as conn:
        return compare_cross_game(services.store, services.profile, conn, query=query, current_game=game)


def run_chat(client, message, game="cs2"):
    started = client.post("/api/chat", json={"game": game, "message": message})
    assert started.status_code == 202, started.text
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        run = client.get(f"/api/chat/runs/{started.json()['runId']}").json()
        if run["status"] != "running":
            assert run.get("result"), run
            return run
        time.sleep(0.02)
    pytest.fail("Chat run did not finish")


@pytest.fixture
def walkthrough(services):
    for sid, before, after in WALKTHROUGH:
        assert value_of(services, "valorant", sid)["value"] == before
        record(services.store, "valorant", [(sid, after)])
    return services


def test_walkthrough_evidence_retains_values_and_reversions(walkthrough, client):
    with closing(walkthrough.store.connect()) as conn:
        evidence = cross_game_evidence(walkthrough.store, walkthrough.profile, conn, "valorant", "cs2")
        assert conn.execute("SELECT count(*) FROM change_events").fetchone()[0] == 17
    edits = {sid: o for sid, o in evidence["sourceSettings"].items() if o["manualEditCount"]}
    assert len(edits) == 14
    assert not evidence["confirmedFacts"] and not evidence["confirmedPriorities"]
    assert edits["val.general.sensitivity_aim"]["value"] == 0.4
    assert edits["val.video.anisotropic_filtering"]["sourceKind"] == "reverted"
    assert edits["val.general.minimap_zoom"]["sourceKind"] == "reverted"
    assert evidence["targetSettings"]["cs2.kbmouse.mouse_sensitivity"]["value"] == 1.25
    data = compare(walkthrough)
    opportunities = {o["settingId"]: o for o in data["opportunities"]}
    assert opportunities["cs2.video.shader_detail"]["targetValue"] == "0"
    assert opportunities["cs2.video.model_texture_detail"]["targetValue"] == "1"
    assert opportunities["cs2.video.msaa"]["targetValue"] == "2"
    assert opportunities["cs2.video.vsync"]["targetValue"] == "0"
    assert opportunities["cs2.audio.perspective_correction"]["canStage"] is False
    assert "Buy Menu" in opportunities["cs2.kbmouse.key_mic"]["collisionReason"]
    assert "cs2.video.texture_filtering" not in opportunities
    set_condition(walkthrough, "adaptive", selectedGame="cs2")
    profile = client.get("/api/profile?game=cs2").json()
    assert profile["observed"]["crossGameEvidence"]["sourceSettings"]["val.video.material_quality"]["value"] == "low"


@pytest.mark.parametrize("query", BROAD)
def test_walkthrough_chat_retrieves_and_stages_grounded_candidates(walkthrough, client, connected_ollama, fake_model_holder, query):
    set_condition(walkthrough, "adaptive", aiMode="local")
    # A local model can rank the options, but it cannot add an unsupported setting or make up a value.
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "choice_numbers": [999, 2, 1], "reply": "I have no access to your VALORANT data.",
    }])
    run = run_chat(client, query)
    result = run["result"]
    assert run["status"] == "succeeded"
    assert run["validation"]["route"] == result["provenance"]["route"] == "model_cross_game_selection"
    assert run["validation"]["modelCallCount"] == result["provenance"]["modelCallCount"] == 1
    assert run["validation"]["latencyMs"] == result["provenance"]["latencyMs"] == run["latencyMs"]
    assert any(tool["tool"] == "compare_cross_game_settings" and tool["eligibleSettings"] >= 5
               for tool in run["toolCalls"])
    assert result["stagedCount"] == 4
    assert "no access" not in result["reply"]
    assert "Buy Menu" in result["reply"] and "Perspective Correction" in result["reply"]
    assert all(r["crossGame"] and r["transferEvidence"]["game"] == "valorant" for r in result["recommendations"])
    assert value_of(walkthrough, "cs2", "cs2.video.vsync")["value"] == "1"
    assert value_of(walkthrough, "cs2", "cs2.kbmouse.mouse_sensitivity")["value"] == 1.25


def test_focused_advice_and_direction(walkthrough, client):
    set_condition(walkthrough, "adaptive", aiMode="fallback")
    original = "What was my mouse sensitivity in VALORANT, and what should I set it to in CS2?"
    result = run_chat(client, original)["result"]
    assert "0.400" in result["reply"] and "1.27" in result["reply"]
    assert "DPI" in result["reply"] and "FOV" in result["reply"] and "ADS" in result["reply"]
    assert not result["recommendations"]
    record(walkthrough.store, "cs2", [("cs2.kbmouse.mouse_sensitivity", 1.6)])
    reverse = compare(walkthrough, "Transfer my CS2 sensitivity to VALORANT", "valorant")
    assert reverse["sourceGame"] == "cs2" and reverse["targetGame"] == "valorant"
    assert reverse["comparisons"][0]["sensitivityConversion"]["convertedValue"] == 0.503
    assert reverse["opportunities"][0]["canStage"] is False  # preserves an existing manual target choice


@pytest.mark.parametrize("choices,expected", [
    ([("val.video.vsync", "off"), ("val.video.material_quality", "low"), ("val.video.anti_aliasing", "msaa_2x")],
     {"cs2.video.vsync", "cs2.video.shader_detail", "cs2.video.msaa"}),
    ([("val.video.anisotropic_filtering", "16x"), ("val.video.texture_quality", "med")],
     {"cs2.video.texture_filtering", "cs2.video.model_texture_detail"}),
    ([("val.general.sensitivity_aim", .4), ("val.controls.key_team_ptt", "B"), ("val.controls.key_ping", "X")],
     {"cs2.kbmouse.mouse_sensitivity", "cs2.kbmouse.key_mic", "cs2.kbmouse.key_player_ping"}),
    ([], set()),
])
def test_discover_changes_ranking_with_source_choices(services, client, choices, expected):
    record(services.store, "valorant", choices)
    set_condition(services, "adaptive", selectedGame="cs2")
    url = "/api/games/cs2/relevant-now"
    initial = client.get(url).json()
    assert {c["settingId"] for c in initial["items"] if c["triggerGroup"] == "cross_game"} == expected
    assert initial["activeCount"] <= 4
    refreshed = client.post(url + "/refresh").json()
    assert refreshed["items"] == initial["items"]
    assert refreshed["createdAt"] == initial["createdAt"]


def test_same_value_different_evidence_and_unrelated_request(services, client):
    set_condition(services, "adaptive", aiMode="fallback")
    record(services.store, "valorant", [("val.video.vsync", "off"), ("val.video.vsync", "on")])
    draft = services.proposals.create("valorant", source="rules", run_id=None, title="Test suggestion",
                                      items=[{"settingId": "val.video.vsync", "proposedValue": "off"}])
    services.proposals.apply(draft["id"], [draft["items"][0]["id"]], None)
    applied = compare(services)
    found = next(o for o in applied["opportunities"] if o["settingId"] == "cs2.video.vsync")
    assert found["source"]["sourceKind"] == "rule_applied" and not found["canStage"]
    reset(services.store, services.settings.scenario_dir, services.settings.backup_dir, "default", backup=False)
    set_condition(services, "adaptive", aiMode="fallback")
    record(services.store, "valorant", [("val.video.vsync", "off")])
    manual = compare(services)
    found = next(o for o in manual["opportunities"] if o["settingId"] == "cs2.video.vsync")
    assert found["source"]["sourceKind"] == "user_manual" and found["canStage"]
    unrelated = run_chat(client, "Where is master volume in CS2?")["result"]
    assert "crossGameOpportunities" not in unrelated and not unrelated.get("stagedCount")


def test_no_history_abstention(services, client):
    set_condition(services, "adaptive", aiMode="fallback")
    result = run_chat(client, BROAD[0])["result"]
    assert not result["recommendations"] and not result["crossGameOpportunities"]
    assert "no current VALORANT edits" in result["reply"]


def test_explicit_fact_is_distinct_from_default_and_weak_inspection(services, client):
    set_condition(services, "adaptive", aiMode="fallback")
    first = client.get("/api/games/valorant/relevant-now").json()
    card = next(c for c in first["items"] if c["kind"] == "inspect")
    client.post("/api/games/valorant/relevant-now/check", json={"checkId": card["cardId"]})
    with closing(services.store.connect()) as conn:
        view = cross_game_evidence(services.store, services.profile, conn, "valorant", "cs2")
        assert view["weakInspections"][0]["settingId"] == card["settingId"]
        assert not view["confirmedFacts"]
    assert not compare(services)["opportunities"]
    response = client.post("/api/profile/personal-facts", json={
        "factKey": "mouse_sensitivity", "valueText": "0.35", "originGame": "valorant", "source": "user_explicit"
    })
    assert response.status_code == 200, response.text
    sensitivity = compare(services)["opportunities"][0]
    assert sensitivity["source"]["sourceKind"] == "default"
    assert "confirmedFactId" in sensitivity["source"] and sensitivity["canStage"]


def test_scoped_sensitivity_and_out_of_range_hipfire_remain_read_only(services, client):
    set_condition(services, "adaptive", aiMode="fallback")
    sid = "val.general.sensitivity_aim"
    record(services.store, "valorant", [(sid, .4)])
    scoped = run_chat(client, "Stage a match for my VALORANT scoped sensitivity in CS2.")["result"]
    assert not scoped["recommendations"]
    record(services.store, "valorant", [(sid, 3.0)])
    hipfire = run_chat(client, "What was my mouse sensitivity in VALORANT, and what should I set it to in CS2?")["result"]
    assert not hipfire["crossGameComparisons"][0]["sensitivityConversion"]["convertible"]
    assert "outside the valid CS2 slider values" in hipfire["reply"]
