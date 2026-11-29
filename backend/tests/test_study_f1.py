"""Regression tests for the F1 study-system fixes (timed-out sources, expiry, authorship, projection, telemetry)."""
from __future__ import annotations

import hashlib
import time
from contextlib import closing
from datetime import timedelta
from uuid import uuid4

from app.domain.db import loads, write_tx
from app.study import repository

from .test_acceptance_stress import (  # noqa: F401  (fixtures are re-exported for pytest)
    CS_VOL, EXP, SENS, STUDIES, VAL_VOL, VSYNC, _ui, acc_app, api, apath, attempt_tables, clock, create, detail, edit,
    export, finish, ok, prepare, reach, run_task, start, timeout, ws,
)


def events_of(data, event_type, **where):
    return [e for e in data["events"] if e["type"] == event_type
            and all(e[key] == value for key, value in where.items())]


# --------------------------------------------------------------- D-TIMEOUT-PREREQ: selection, labelling, export


def test_newest_completed_or_timed_out_attempt_is_the_source_and_abandoned_needs_an_override(api, clock):
    study = create(api)
    first = run_task(api, study, "A1")
    retry = timeout(api, clock, ok(prepare(api, study, "A1", {"reason": "retry"}, EXP)), [("valorant", SENS, 0.61)])
    b1 = ok(prepare(api, study, "B1"))
    assert b1["dependency"]["sourceAttemptIds"] == [retry["attemptId"]]
    assert detail(api, b1)["dependency"]["sourceStatus"] == "timed_out"
    older = ok(prepare(api, study, "B1", {"reason": "use the first", "sourceAttemptOverride": first["attemptId"]}, EXP))
    assert detail(api, older)["dependency"]["sourceStatus"] == "completed"

    other = create(api, "R3")
    abandoned = ok(prepare(api, other, "A1"))
    start(api, abandoned)
    finish(api, abandoned, "abandoned")
    refused = prepare(api, other, "B1")
    assert refused.status_code == 409 and refused.json()["error"] == "dependency_missing"
    chosen = ok(prepare(api, other, "B1", {"sourceAttemptOverride": abandoned["attemptId"], "reason": "A1 abandoned"}, EXP))
    assert detail(api, chosen)["dependency"]["sourceStatus"] == "abandoned"


def test_timed_out_a3_feeds_the_recovery_probe_and_the_label_reaches_scores_and_csv(api, clock):
    study = create(api)
    run_task(api, study, "A1")
    run_task(api, study, "A2")
    a3 = timeout(api, clock, ok(prepare(api, study, "A3")), [("valorant", VAL_VOL, 60)])
    a4 = ok(prepare(api, study, "A4"))
    info = detail(api, a4)
    assert info["dependency"]["sourceStatus"] == "timed_out" and info["dependency"]["recoveryTarget"] == 80
    assert [m["sourceEventId"] for m in info["dependency"]["copiedEvents"]]
    start(api, a4)
    edit(api, a4, "valorant", VAL_VOL, 80)
    finish(api, a4)
    assert detail(api, a4)["score"]["sourceStatus"] == "timed_out"
    data = export(api, study)
    assert data["dependencies"][a4["attemptId"]]["sourceStatus"] == "timed_out"
    row = next(s for s in data["scores"] if s["attemptId"] == a4["attemptId"])
    assert row["sourceStatus"] == "timed_out" and row["success"] is True
    assert next(s for s in data["scores"] if s["attemptId"] == a3["attemptId"])["sourceStatus"] == "completed"
    for table, key in (("scores", "sourceStatus"), ("attempts", "sourceStatus")):
        csv = api.get(f"{STUDIES}/{study['studyId']}/export.csv", params={"table": table}, headers=EXP).text
        assert key in csv.splitlines()[0] and "timed_out" in csv


def test_a1_inspections_of_a_timed_out_a1_still_inform_b1(api, clock):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    event = {"clientEventId": uuid4().hex, "workspaceId": a1["workspaceId"], "type": "setting_inspected",
             "settingId": "val.video.anti_aliasing", "clientTs": repository.stamp(),
             "payload": {"method": "label_click", "game": "valorant"}}
    ok(api.post("/api/study/events", headers=ws(a1), json={"events": [event]}))
    clock.now = repository.clock() + timedelta(seconds=10_000)
    assert ok(api.get(apath(a1)))["status"] == "timed_out"
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    weak = ok(api.get("/api/profile?game=cs2", headers=ws(b1)))["observed"]["crossGameEvidence"]["weakInspections"]
    assert [item["settingId"] for item in weak] == ["val.video.anti_aliasing"]


# --------------------------------------------------------------- D-LATE-LAZY: timer and write guard


def test_deadline_expiry_runs_without_any_request_and_cancels_open_runs(api, acc_app, clock):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    manager = acc_app.state.workspaces
    clock.now += timedelta(seconds=10_000)
    deadline = time.monotonic() + 5
    while manager.attempt(a1["attemptId"])["status"] == "in_progress" and time.monotonic() < deadline:
        time.sleep(0.1)
    assert manager.attempt(a1["attemptId"])["status"] == "timed_out", "nothing but the deadline timer touched the attempt"


def test_a_restarted_server_rearms_expiry_for_in_progress_attempts(acc_app, clock):
    from fastapi.testclient import TestClient

    with TestClient(acc_app) as first:
        study = create(first)
        a1 = ok(prepare(first, study, "A1"))
        start(first, a1)
    clock.now += timedelta(seconds=10_000)
    with TestClient(acc_app):
        manager = acc_app.state.workspaces
        deadline = time.monotonic() + 5
        while manager.attempt(a1["attemptId"])["status"] == "in_progress" and time.monotonic() < deadline:
            time.sleep(0.1)
        assert manager.attempt(a1["attemptId"])["status"] == "timed_out"


def test_proposal_staging_is_refused_after_the_deadline_and_recorded(api, acc_app, clock):
    study = create(api)
    reach(api, study, "B2")
    b2 = ok(prepare(api, study, "B2"))
    start(api, b2)
    manager = acc_app.state.workspaces
    services = manager.services(manager.workspace(b2["workspaceId"]))
    item = {"settingId": VSYNC, "proposedValue": "0", "why": "x", "tradeoff": None, "confidence": "high",
            "dimensions": ["performance"], "basedOn": None}

    def stage(run_id):
        with closing(services.store.connect()) as conn, write_tx(conn):
            return services.proposals.auto_stage_for_run(conn, "cs2", source="ai", run_id=run_id, title="t", items=[item])

    assert stage("run_before_deadline")["proposalId"]
    clock.now += timedelta(seconds=10_000)                    # past the deadline before the timer has run
    refused = stage("run_after_deadline")
    assert refused["proposalId"] is None and refused["stagedCount"] == 0
    assert [p["run_id"] for p in attempt_tables(acc_app, b2)["proposals"]] == ["run_before_deadline"]
    assert events_of(export(api, study), "ai_proposal_blocked_after_deadline", attempt_id=b2["attemptId"])


# --------------------------------------------------------------- D-SCORE-ACTOR


def test_scores_record_who_changed_each_criterion_and_the_recovery_method_actor(api):
    study = create(api)
    run_task(api, study, "A1")
    a2 = ok(prepare(api, study, "A2"))
    start(api, a2)
    edit(api, a2, "valorant", "val.video.texture_quality", "high")
    edit(api, a2, "valorant", "val.video.detail_quality", "high", experimenter=True)
    finish(api, a2)
    score = detail(api, a2)["score"]
    by_setting = {c["settingId"]: c for c in score["criteria"]}
    assert by_setting["val.video.texture_quality"]["changedBy"] == ["participant"]
    assert by_setting["val.video.texture_quality"]["experimenterAssisted"] is False
    assert by_setting["val.video.detail_quality"]["changedBy"] == ["experimenter"]
    assert score["experimenterAssisted"] is True
    assert all(c["changedBy"] == [] for c in score["criteria"] if c["before"] == c["after"])

    reach_a4 = create(api, "R4")
    reach(api, reach_a4, "A4")
    a4 = ok(prepare(api, reach_a4, "A4"))
    start(api, a4)
    edit(api, a4, "valorant", VAL_VOL, 80, experimenter=True)
    finish(api, a4)
    recovery = detail(api, a4)["score"]
    assert recovery["method"] == "manual" and recovery["methodActor"] == "experimenter"
    assert recovery["criteria"][0]["changedBy"] == ["experimenter"]


def test_an_intervention_note_marks_the_score_experimenter_assisted(api):
    study = create(api)
    run_task(api, study, "A1")
    a2 = ok(prepare(api, study, "A2"))
    start(api, a2)
    edit(api, a2, "valorant", "val.video.texture_quality", "high")
    ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json={
        "attemptId": a2["attemptId"], "kind": "intervention", "text": "Helped them find the menu"}))
    finish(api, a2)
    score = detail(api, a2)["score"]
    assert score["experimenterAssisted"] is True
    assert all(c["experimenterAssisted"] is False for c in score["criteria"]), "no criterion was changed by the experimenter"


# --------------------------------------------------------------- D-LEAK-SESSION


def test_session_projection_hides_the_condition_from_participants_only(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    participant = ok(api.get("/api/session", headers=ws(a1)))
    assert "condition" not in participant and participant["features"] == {"history": False, "adaptive": False}
    assert "condition" not in ok(api.put("/api/session", headers=ws(a1), json={"selectedGame": "valorant"}))
    assert ok(api.get("/api/session", headers=ws(a1, experimenter=True)))["condition"] == "baseline"
    assert ok(api.get("/api/session", headers=ws(study["freeWorkspaceId"])))["condition"] in ("baseline", "adaptive")
    assert ok(api.get("/api/session"))["condition"] in ("baseline", "adaptive")

    adaptive = create(api, "R6")
    reach(api, adaptive, "B1")
    b1 = ok(prepare(api, adaptive, "B1"))
    start(api, b1)
    session = ok(api.get("/api/session", headers=ws(b1)))
    assert "condition" not in session and session["features"] == {"history": True, "adaptive": True}


# --------------------------------------------------------------- D-EVENT-LATE-LABEL


def test_only_events_accepted_after_the_attempt_finished_are_labelled(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    ok(api.post("/api/study/events", headers=ws(a1), json={"events": [_ui("in-task", a1["workspaceId"])]}))
    finish(api, a1)
    ok(api.post("/api/study/events", json={"events": [_ui("after", a1["workspaceId"]),
                                                       _ui("free", study["freeWorkspaceId"])]}))
    rows = {e["client_event_id"]: loads(e["payload_json"]) for e in export(api, study)["events"] if e["client_event_id"]}
    assert "receivedAfterFinish" not in rows["in-task"] and "receivedAfterFinish" not in rows["free"]
    assert rows["after"]["receivedAfterFinish"] is True and rows["after"]["tabId"] == "audio"


# --------------------------------------------------------------- gaps


def test_export_manifest_carries_definition_hashes_and_the_commit_at_export(api, acc_app):
    study = create(api)
    manifest = export(api, study)["manifest"]
    root = acc_app.state.workspaces.default.settings.project_root / "data" / "study"
    for name in ("protocol_v1.json", "rubric_v1.json"):
        assert manifest["definitionHashes"][name] == hashlib.sha256((root / name).read_bytes()).hexdigest()
        assert manifest["definitionHashesAtExport"][name] == manifest["definitionHashes"][name]
    assert manifest["gitCommitAtExport"] and "gitCommit" in manifest


def test_client_queue_gap_counts_are_recorded_once_per_report(api):
    study = create(api)
    batch = {"events": [_ui("gap-event", study["freeWorkspaceId"])],
             "meta": {"reportId": "r1", "failedFlushes": 3, "droppedEvents": 2}}
    assert ok(api.post("/api/study/events", json=batch))["accepted"] == 1
    ok(api.post("/api/study/events", json={**batch, "events": [_ui("gap-event-2", study["freeWorkspaceId"])]}))
    ok(api.post("/api/study/events", json={"events": [_ui("clean", study["freeWorkspaceId"])],
                                           "meta": {"reportId": "r2", "failedFlushes": 0, "droppedEvents": 0}}))
    gaps = events_of(export(api, study), "client_telemetry_gap")
    assert len(gaps) == 1 and loads(gaps[0]["payload_json"]) == {"failedFlushes": 3, "droppedEvents": 2}


def test_discover_offers_are_logged_once_per_generated_card_set(api):
    study = create(api)
    run_task(api, study, "A1")
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    cards = ok(api.get("/api/games/cs2/relevant-now", headers=ws(b1)))["items"]
    ok(api.get("/api/games/cs2/relevant-now", headers=ws(b1)))
    offers = events_of(export(api, study), "discover_offered", attempt_id=b1["attemptId"])
    assert len(offers) == 1 and offers[0]["actor"] == "system" and offers[0]["game"] == "cs2"
    payload = loads(offers[0]["payload_json"])
    assert [c["cardId"] for c in payload["cards"]] == [c["cardId"] for c in cards]
    assert all(set(c) == {"cardId", "kind", "settingId"} for c in payload["cards"])
    refreshed = ok(api.post("/api/games/cs2/relevant-now/refresh", headers=ws(b1)))
    again = events_of(export(api, study), "discover_offered", attempt_id=b1["attemptId"])
    assert len(again) == (1 if refreshed.get("createdAt") == payload["createdAt"] else 2)


def test_navigation_probes_join_by_attempt_or_free_workspace(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    base = {"kind": "navigation_probe", "text": "Found it on the second try", "target": "val.audio.overall_volume",
            "startTs": "2026-11-29T10:00:00+00:00", "endTs": "2026-11-29T10:00:42+00:00", "outcome": "found"}
    attempt_note = ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json={**base, "attemptId": a1["attemptId"]}))
    free_note = ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json=base))
    assert attempt_note["target"] == base["target"] and free_note["attemptId"] is None
    probes = events_of(export(api, study), "navigation_probe")
    assert {e["workspace_id"] for e in probes} == {a1["attemptId"], study["freeWorkspaceId"]}
    assert all(loads(e["payload_json"])["endTs"] == base["endTs"] and e["actor"] == "experimenter" for e in probes)
    for bad in ({"target": None}, {"endTs": "2026-11-29T09:00:00+00:00"}, {"startTs": "yesterday"}):
        response = api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json={**base, **bad})
        assert response.status_code in (400, 422), bad
    plain = api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP,
                     json={"kind": "note", "text": "x", "target": "val.audio.overall_volume"})
    assert plain.status_code in (400, 422)
