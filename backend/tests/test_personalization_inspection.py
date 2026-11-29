from contextlib import closing
from datetime import datetime, timedelta
from time import monotonic, sleep
from uuid import uuid4

from app.domain.cross_game import compare_cross_game
from app.domain.db import loads
from app.study import repository

from .test_study_lifecycle import (
    EXP, SENS, api, create, detail, edit, export, finish, get_values, ok, prepare, start, study_app, workspace,
)

AA = "val.video.anti_aliasing"
MSAA = "cs2.video.msaa"
AF = "val.video.anisotropic_filtering"
DISCOVER = "/api/games/cs2/relevant-now"


def inspection_event(attempt, sid, *, method="label_click", event_type="setting_inspected", client_ts=None):
    return {
        "clientEventId": uuid4().hex, "workspaceId": workspace(attempt)["X-GamePlan-Workspace"],
        "type": event_type, "settingId": sid, "clientTs": client_ts or repository.stamp(),
        "payload": {"method": method, "game": "valorant"},
    }


def post_events(api, attempt, *events, experimenter=False):
    return ok(api.post("/api/study/events", headers=workspace(attempt, experimenter=experimenter),
                       json={"events": list(events)}))


def inspections(api, attempt):
    return ok(api.get("/api/profile?game=cs2", headers=workspace(attempt)))["observed"]["crossGameEvidence"]["weakInspections"]


def test_identical_configurations_get_different_discover_and_chat_evidence(api, study_app):
    pair = []
    for participant, looked in [("R2", False), ("R3", True)]:
        study = create(api, participant)
        a1 = ok(prepare(api, study, "A1"))
        start(api, a1)
        if looked:
            post_events(api, a1, inspection_event(a1, AA))
        finish(api, a1)
        b1 = ok(prepare(api, study, "B1"))
        start(api, b1)
        discover = ok(api.get(DISCOVER, headers=workspace(b1)))
        pair.append((b1, discover["items"]))

    (plain, plain_cards), (personalized, personalized_cards) = pair
    for game in ("valorant", "cs2"):
        assert get_values(api, game, workspace(plain)) == get_values(api, game, workspace(personalized))
    assert not inspections(api, plain)
    assert not any(card["crossGame"] for card in plain_cards)
    assert 1 <= len(personalized_cards) <= 4
    card = personalized_cards[0]
    assert card["settingId"] == MSAA and card["kind"] == "inspect" and not card["canStage"]
    assert "inspected" in card["why"] and "without a lasting change" in card["why"]
    assert "VALORANT Anti-Aliasing" in card["why"] and "CS2" in card["why"]
    assert "rendering cost" in card["why"]
    assert inspections(api, personalized) == [card["inspectionEvidence"]]
    assert card["inspectionEvidence"]["strength"] == "weak"
    assert api.post(DISCOVER + "/stage", headers=workspace(personalized),
                    json={"cardId": card["cardId"]}).status_code == 409

    manager = study_app.state.workspaces
    services = manager.services(manager.workspace(personalized["attemptId"]))
    query = "Based on how I configured VALORANT, help me configure CS2."
    with closing(services.store.connect()) as conn:
        services.store.update_session(conn, aiMode="fallback")
        comparison = compare_cross_game(
            services.store, services.profile, conn, current_game="cs2", query=query,
        )
    assert comparison["weakInspections"] == [card["inspectionEvidence"]]
    assert len(comparison["opportunities"]) == 1
    opportunity = comparison["opportunities"][0]
    assert opportunity["settingId"] == MSAA and opportunity["targetValue"] is None and not opportunity["canStage"]
    assert "without a lasting change" in opportunity["basedOn"]
    headers = workspace(personalized)
    chat = ok(api.post("/api/chat", headers=headers, json={"game": "cs2", "message": query}))
    deadline = monotonic() + 5
    while monotonic() < deadline:
        run = ok(api.get(f"/api/chat/runs/{chat['runId']}", headers=headers))
        if run["status"] != "running":
            break
        sleep(0.01)
    result = run["result"]
    assert result["crossGameOpportunities"] == [opportunity]
    assert "inspected VALORANT Anti-Aliasing without a lasting change" in result["reply"]
    assert not result["recommendations"] and not result.get("stagedCount")


def test_repetition_is_capped_and_reversions_remain_weak(api):
    study = create(api, "R4")
    scores = []
    for count in (1, 3, 24):
        options = {"reason": f"Rehearsal with {count} inspections"} if count != 1 else {}
        a1 = ok(prepare(api, study, "A1", options, EXP))
        start(api, a1)
        edit(api, a1, "valorant", SENS, 0.4)
        before = get_values(api, "valorant", workspace(a1))[AF]["value"]
        edit(api, a1, "valorant", AF, "2x" if before != "2x" else "16x")
        post_events(api, a1, *(inspection_event(a1, AF) for _ in range(count)))
        edit(api, a1, "valorant", AF, before)
        finish(api, a1)
        b1 = ok(prepare(api, study, "B1", options, EXP))
        start(api, b1)
        cards = ok(api.get(DISCOVER, headers=workspace(b1)))["items"]
        sensitivity, filtering = cards[:2]
        assert sensitivity["settingId"] == "cs2.kbmouse.mouse_sensitivity"
        assert sensitivity["canStage"]
        # A useful short rationale retains both values and the conversion uncertainty.
        assert all(fragment in sensitivity["why"] for fragment in ("0.400", "1.27", "DPI", "FOV", "ADS"))
        assert "0.07 / 0.022" not in sensitivity["why"]
        assert filtering["settingId"] == "cs2.video.texture_filtering"
        assert filtering["transferEvidence"]["sourceKind"] == "reverted"
        assert filtering["kind"] == "inspect" and not filtering["canStage"]
        assert filtering["inspectionEvidence"]["count"] == count
        assert filtering["score"] < sensitivity["score"]
        scores.append(filtering["score"])
        finish(api, b1)
    assert scores[0] < scores[1] == scores[2]


def test_only_selected_a1_and_deliberate_participant_events_copy(api):
    study = create(api, "R5")
    selected = ok(prepare(api, study, "A1"))
    start(api, selected)
    legitimate = inspection_event(selected, AA, method="ask_details")
    assert post_events(api, selected, legitimate, legitimate) == {"accepted": 1, "duplicates": 1}
    ignored = "val.video.vsync"
    post_events(api, selected, inspection_event(selected, ignored), experimenter=True)
    post_events(api, selected, inspection_event(selected, ignored, method="hover"),
                inspection_event(selected, ignored, method="focus"),
                inspection_event(selected, ignored, event_type="menu_navigated"),
                inspection_event(selected, ignored, event_type="workspace_tab_navigated"),
                inspection_event(selected, "val.video.unknown_setting"))
    finish(api, selected)

    other = create(api, "R6")
    newer = ok(prepare(api, study, "A1", {"reason": "Retry fixture"}, EXP))
    other_a1 = ok(prepare(api, other, "A1"))
    for attempt in (newer, other_a1):
        start(api, attempt)
        post_events(api, attempt, inspection_event(attempt, ignored))
        finish(api, attempt)
    free = study["freeWorkspaceId"]
    post_events(api, free, inspection_event(free, ignored))
    for task in ("A2", "A3", "A4"):
        attempt = ok(prepare(api, study, task))
        start(api, attempt)
        post_events(api, attempt, inspection_event(attempt, ignored))
        if task == "A3":
            edit(api, attempt, "valorant", "val.audio.overall_volume", 60)
        finish(api, attempt)

    b1 = ok(prepare(api, study, "B1", {"sourceAttemptOverride": selected["attemptId"]}, EXP))
    report = export(api, study)
    original = next(e for e in report["events"] if e["client_event_id"] == legitimate["clientEventId"])
    [copied] = inspections(api, b1)
    assert copied["settingId"] == AA and copied["sourceAttemptId"] == selected["attemptId"]
    assert copied["count"] == 1
    assert copied["sourceEvents"] == [{
        "eventId": original["event_id"], "observedAt": original["ts_utc"], "clientTs": original["client_ts"],
    }]
    [stored] = report["attemptDatabases"][b1["attemptId"]]["evidence"]
    assert loads(stored["detail"])["sourceEvents"] == copied["sourceEvents"]

    overridden = ok(prepare(api, study, "B1", {"reason": "Default override", "sourceAttemptOverride": "default"}, EXP))
    assert not inspections(api, overridden)


def test_late_delivery_keeps_frozen_a1_results_and_excludes_post_finish_actions(api, monkeypatch):
    now = datetime.fromisoformat("2026-11-29T19:00:00+00:00")
    monkeypatch.setattr(repository, "clock", lambda: now)
    study = create(api, "R7")
    a1 = ok(prepare(api, study, "A1"))
    post_events(api, a1, inspection_event(a1, "val.video.bloom"))
    start(api, a1)
    buffered = inspection_event(a1, AA)
    now += timedelta(seconds=2)
    finish(api, a1)
    frozen = detail(api, a1)
    now += timedelta(milliseconds=250)
    post_events(api, a1, inspection_event(a1, AF, client_ts="unavailable"),
                inspection_event(a1, "val.video.vsync"))
    now += timedelta(seconds=2)
    post_events(api, a1, buffered, inspection_event(a1, "val.video.material_quality", client_ts="unavailable"))
    b1 = ok(prepare(api, study, "B1"))
    assert {item["settingId"] for item in inspections(api, b1)} == {AA, AF}
    later = detail(api, a1)
    assert later["finalSnapshot"] == frozen["finalSnapshot"] and later["score"] == frozen["score"]
