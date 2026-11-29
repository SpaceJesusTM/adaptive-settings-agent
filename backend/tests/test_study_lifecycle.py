from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.catalog.loader import value_in_domain
from app.config import get_settings
from app.domain.db import loads, now_iso
from app.main import create_app
from app.services import build_services
from app.study import repository
from app.study.export import reconstruct_committed
from .conftest import FakeChatModel

EXP = {"X-GamePlan-Actor": "experimenter"}
WINDOW = {"clientWindowId": "one"}
STUDIES = "/api/study/studies"
SENS = "val.general.sensitivity_aim"
VAL_VOL = "val.audio.overall_volume"
CS_VOL = "cs2.audio.master_volume"


@pytest.fixture
def study_app(tmp_path, monkeypatch, fake_model_holder, settings):
    monkeypatch.setenv("CSC2524_DB_PATH", str(tmp_path / "study test" / "developer.db"))
    get_settings.cache_clear()
    try:
        config = replace(settings, db_path=get_settings().db_path, backup_dir=tmp_path / "backups")
        factory = lambda _settings: (fake_model_holder["model"], fake_model_holder["model"])
        app = create_app(build_services(config, model_factory=factory))
        yield app
    finally:
        get_settings.cache_clear()


@pytest.fixture
def api(study_app):
    with TestClient(study_app) as client:
        yield client


def ok(response):
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def create(api, participant="P01"):
    return ok(api.post(STUDIES, json={"participantId": participant, "notes": "Scripted rehearsal"}, headers=EXP))


def prepare(api, study, task, body=None, actor=None):
    return api.post(f"{STUDIES}/{study['studyId']}/tasks/{task}/attempts", json=body or {}, headers=actor or {})


def attempt_path(attempt):
    return f"/api/study/attempts/{attempt['attemptId']}"


def workspace(attempt, *, experimenter=False):
    key = attempt["workspaceId"] if isinstance(attempt, dict) else attempt
    return {"X-GamePlan-Workspace": key, **(EXP if experimenter else {})}


def start(api, attempt):
    return ok(api.post(attempt_path(attempt) + "/start", json=WINDOW))


def finish(api, attempt, reason="declared"):
    return ok(api.post(attempt_path(attempt) + "/finish", json={**WINDOW, "reason": reason}))


def edit(api, attempt, game, sid, value, *, experimenter=False):
    return ok(api.put(f"/api/games/{game}/settings/{sid}", json={"value": value},
                      headers=workspace(attempt, experimenter=experimenter)))


def detail(api, attempt):
    return ok(api.get(attempt_path(attempt) + "/detail", headers=EXP))


def get_values(api, game, headers=None):
    return ok(api.get(f"/api/games/{game}/state", headers=headers or {}))["values"]


def export(api, study):
    return ok(api.get(f"{STUDIES}/{study['studyId']}/export", headers=EXP))


def assert_participant_safe(value):
    if isinstance(value, dict):
        assert not (set(value) & {"condition", "rubric", "rubricVersion", "score", "scores", "seeds", "initialSnapshot",
                                 "finalSnapshot", "recoveryTarget", "sourceSnapshotIds", "copiedEvents"})
        for item in value.values():
            assert_participant_safe(item)
    elif isinstance(value, list):
        for item in value:
            assert_participant_safe(item)


def test_catalogue_mappings_and_full_study_workflow(api, study_app):
    manager = study_app.state.workspaces
    protocol = ok(api.get("/api/study/protocol"))
    assert protocol["version"] == "v1"
    assert [task["taskId"] for task in protocol["tasks"]] == ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"]
    assert [task["capSeconds"] for task in protocol["tasks"]] == [420, 300, 240, 60] * 2
    assert set(protocol["tasks"][0]) == {"taskId", "order", "name", "instruction", "game", "capSeconds", "kind"}
    assert_participant_safe(protocol)
    for task in protocol["tasks"]:
        rubric = manager.rubric["tasks"][task["taskId"]]
        seeds = rubric.get("seeds", {})
        for sid, value in seeds.items():
            assert value_in_domain(manager.default.registry.setting(task["game"], sid), value), sid
        for criterion in rubric.get("criteria", []):
            setting = manager.default.registry.setting(task["game"], criterion["settingId"])
            assert setting is not None
            assert all(value_in_domain(setting, v) for v in criterion["full"] + criterion["partial"])
        if recovery := rubric.get("recoverySettingId"):
            assert manager.default.registry.setting(task["game"], recovery) is not None

    study = create(api)
    attempts = {}
    for task in protocol["tasks"]:
        tid, game = task["taskId"], task["game"]
        attempt = attempts[tid] = ok(prepare(api, study, tid))
        assert_participant_safe(attempt)
        initial = detail(api, attempt)["initialSnapshot"]["values"]
        rules = manager.rubric["tasks"][tid]
        assert all(initial[k] == v for k, v in rules.get("seeds", {}).items())
        assert start(api, attempt)["status"] == "in_progress"
        if tid == "A1":
            edit(api, attempt, game, SENS, 0.77)
        elif tid == "A2":
            edit(api, attempt, game, "val.video.texture_quality", "med")
            edit(api, attempt, game, SENS, 0.72)
            edit(api, attempt, game, SENS, 0.77)
            edit(api, attempt, game, VAL_VOL, 91)
        elif tid == "B1":
            edit(api, attempt, game, "cs2.audio.master_volume", 0.66)
        elif tid == "B2":
            response = ok(api.post("/api/proposals", headers=workspace(attempt), json={
                "game": game, "source": "rules",
                "items": [{"settingId": "cs2.video.msaa", "proposedValue": "0", "why": "Uncommitted draft"}],
            }))
            assert response["status"] == "pending"
        elif tid in {"A3", "B3"}:
            targets = [{"settingId": item["settingId"], "value": item["full"][0]} for item in rules["criteria"]]
            ok(api.post(f"/api/games/{game}/batch", json={"changes": targets}, headers=workspace(attempt)))
        elif tid in {"A4", "B4"}:
            recovery = detail(api, attempt)["dependency"]
            assert recovery["status"] == "resolved"
            assert len(recovery["copiedEvents"]) == 1
            assert len(recovery["sourceSnapshotIds"]) == 1
            sid = rules["recoverySettingId"]
            if tid == "A4":
                source = recovery["copiedEvents"][0]["batchId"]
                assert api.get(f"/api/games/{game}/history", headers=workspace(attempt)).json()["error"] == "baseline_condition"
                assert api.post(f"/api/history/{source}/undo", json={}, headers=workspace(attempt)).json()["error"] == "baseline_condition"
                assert api.post(f"/api/history/{source}/restage", headers=workspace(attempt)).json()["error"] == "baseline_condition"
                ok(api.get(f"/api/games/{game}/history", headers=workspace(attempt, experimenter=True)))
                edit(api, attempt, game, sid, 80)
            else:
                source = recovery["copiedEvents"][0]["batchId"]
                history = ok(api.get(f"/api/games/{game}/history", headers=workspace(attempt)))
                assert [[e["settingId"] for e in row["events"]] for row in history] == [[sid]]
                ok(api.post(f"/api/history/{source}/undo", json={}, headers=workspace(attempt)))
        completed = finish(api, attempt)
        assert completed["status"] == "completed"
        assert_participant_safe(ok(api.get(attempt_path(attempt))))
        assert ok(api.get(attempt_path(attempt), headers=EXP))["condition"] == ("baseline" if tid.startswith("A") else "adaptive")
        assert api.get(attempt_path(attempt) + "/detail").status_code == 403

    view = ok(api.get(f"{STUDIES}/{study['studyId']}"))
    assert_participant_safe(view)
    assert all(task["status"] == "completed" for task in view["tasks"])
    note = ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP,
                       json={"attemptId": attempts["B2"]["attemptId"], "kind": "hint", "text": "Test only"}))
    assert note["taskId"] == "B2"
    assessment = ok(api.post(f"{STUDIES}/{study['studyId']}/assessments",
                             json={"instrument": "pre", "responses": {"experience": [1, "sometimes"]}}))
    assert assessment["responses"] == {"experience": [1, "sometimes"]}
    event = {"clientEventId": "unique-study-ui-event", "clientWindowId": "second", "type": "setting_inspected",
             "workspaceId": attempts["B2"]["workspaceId"], "clientTs": now_iso(), "payload": {"method": "label_click"}}
    assert ok(api.post("/api/study/events", json={"events": [event, event]})) == {"accepted": 1, "duplicates": 1}
    assert ok(api.post("/api/study/events", json={"events": [event]})) == {"accepted": 0, "duplicates": 1}

    data = export(api, study)
    assert data["manifest"]["rubricVersion"] == "v1"
    assert data["manifest"]["modelTag"] == "fake-model:test"
    assert data["manifest"]["scenarios"]["default"]["simulatedHardware"]["gpuVendor"] == "NVIDIA"
    assert data["manifest"]["gitCommit"]
    assert len(data["attempts"]) == len(data["scores"]) == 8
    assert len(data["snapshots"]) == 16
    assert len(data["notes"]) == 2
    assert data["assessments"][0]["responses"] == assessment["responses"]
    assert [row["seq"] for row in data["events"]] == sorted(row["seq"] for row in data["events"])
    assert [e["client_window_id"] for e in data["events"] if e["client_event_id"] == event["clientEventId"]] == ["second"]
    assert any(loads(e["payload_json"]).get("changeEventIds") for e in data["events"] if e["source"] == "api")
    assert all(a["elapsedMs"] >= 0 and a["aiTiming"]["derived"] for a in data["attempts"])
    assert all(item["matches"] for item in data["validation"]["reconstruction"].values())
    scores = {row["taskId"]: row for row in data["scores"]}
    assert scores["A1"]["scored"] is scores["B1"]["scored"] is False
    assert scores["A2"]["initialPoints"] == scores["B2"]["initialPoints"] == 2
    assert scores["A3"]["initialPoints"] == scores["B3"]["initialPoints"] == 0
    assert scores["A2"]["finalPoints"] == 2.5 and scores["A2"]["partialCount"] == 1
    assert [v["settingId"] for v in scores["A2"]["protectedSettingViolations"]] == [VAL_VOL]
    assert {(v["settingId"], v["restoredByFinish"]) for v in scores["A2"]["processViolations"]} == {(VAL_VOL, False), (SENS, True)}
    assert scores["A3"]["success"] and scores["B3"]["success"]
    assert scores["A4"]["success"] and scores["B4"]["success"] and scores["B4"]["method"] == "undo"
    assert scores["B2"]["finalPoints"] == 2
    for tid in ("A2", "A3", "B2", "B3"):
        aid = attempts[tid]["attemptId"]
        snapshots = {row["phase"]: row for row in data["snapshots"] if row["attemptId"] == aid}
        for phase in ("initial", "final"):
            values = snapshots[phase]["values"]
            independent = sum(1 if values[item["settingId"]] in item["full"]
                              else 0.5 if values[item["settingId"]] in item["partial"] else 0
                              for item in manager.rubric["tasks"][tid]["criteria"])
            assert independent == scores[tid]["initialPoints" if phase == "initial" else "finalPoints"]
        assert reconstruct_committed(snapshots["initial"], snapshots["final"], data["attemptDatabases"][aid]["change_events"],
                                     attempts[tid]["game"])["matches"]
    b2_final = next(s for s in data["snapshots"] if s["attemptId"] == attempts["B2"]["attemptId"] and s["phase"] == "final")
    assert len(b2_final["pendingDrafts"]) == 1
    for table, count in [("attempts", 8), ("events", len(data["events"])), ("scores", 8)]:
        response = api.get(f"{STUDIES}/{study['studyId']}/export.csv", params={"table": table}, headers=EXP)
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
        assert len(list(csv.DictReader(io.StringIO(response.text)))) == count
    assert api.get(f"{STUDIES}/{study['studyId']}/export").status_code == 403
    assert api.get(STUDIES).status_code == 403


def test_a1_evidence_free_exploration_and_participant_isolation(api, study_app):
    first, second = create(api), create(api, "P02")
    a1 = ok(prepare(api, first, "A1"))
    start(api, a1)
    manual = edit(api, a1, "valorant", SENS, 0.73)
    edit(api, a1, "valorant", VAL_VOL, 55, experimenter=True)
    finish(api, a1)
    a2 = ok(prepare(api, first, "A2"))
    start(api, a2)
    edit(api, a2, "valorant", SENS, 0.92)
    finish(api, a2)
    a3 = ok(prepare(api, first, "A3"))
    start(api, a3)
    edit(api, a3, "valorant", VAL_VOL, 60)
    finish(api, a3)
    free = first["freeWorkspaceId"]
    edit(api, free, "valorant", SENS, 1.13)
    edit(api, second["freeWorkspaceId"], "valorant", SENS, 1.25)
    ok(api.put("/api/session", json={"condition": "adaptive"}, headers=workspace(free)))
    ok(api.post("/api/profile/preferences", json={"dimension": "performance", "direction": "prioritize",
                                                  "scope": "durable"}, headers=workspace(free)))
    assert prepare(api, second, "B1").json()["error"] == "dependency_missing"

    b1 = ok(prepare(api, first, "B1"))
    assert b1["dependency"] == {"status": "resolved", "sourceAttemptIds": [a1["attemptId"]]}
    assert get_values(api, "valorant", workspace(b1))[SENS]["value"] not in (0.73, 0.92, 1.13, 1.25)
    assert get_values(api, "valorant", workspace(b1, experimenter=True))[SENS]["value"] == 0.73
    assert get_values(api, "valorant")[SENS]["value"] not in (0.73, 1.13, 1.25)
    assert get_values(api, "valorant", workspace(free))[SENS]["value"] == 1.13
    assert get_values(api, "valorant", workspace(second["freeWorkspaceId"]))[SENS]["value"] == 1.25
    assert get_values(api, "cs2", workspace(b1))[CS_VOL]["value"] == 0.8
    assert api.get("/api/games/valorant/history", headers=workspace(b1)).status_code == 404
    assert api.get("/api/admin/export", headers=workspace(b1)).status_code == 404
    data = export(api, first)
    tables = data["attemptDatabases"][b1["attemptId"]]
    assert tables["preferences"] == tables["chat_messages"] == tables["personal_setup_facts"] == []
    assert len(tables["change_events"]) == 1 and tables["change_events"][0]["setting_id"] == SENS
    mapped = data["dependencies"][b1["attemptId"]]["copiedEvents"][0]
    assert mapped["sourceEventId"] == manual["events"][0]["eventId"]
    assert mapped["sourceBatchId"] == manual["batchId"]
    manager = study_app.state.workspaces
    assert manager.services(manager.workspace(b1["workspaceId"])).registry is manager.default.registry
    assert (manager.root / first["studyId"] / f"{b1['attemptId']}.db").is_file()
    assert (manager.root / second["studyId"] / "study-free.db").is_file()
    start(api, b1)
    finish(api, b1)
    b2 = ok(prepare(api, first, "B2"))
    assert export(api, first)["attemptDatabases"][b2["attemptId"]]["change_events"] == []
    assert get_values(api, "valorant", workspace(b2, experimenter=True))[SENS]["value"] != 0.73


def test_reload_retry_timeout_and_missing_recovery(study_app, monkeypatch):
    base = datetime.fromisoformat(now_iso())
    moment = [base]
    monkeypatch.setattr(repository, "clock", lambda: moment[0])
    with TestClient(study_app) as client:
        study = create(client)
        a1 = ok(prepare(client, study, "A1"))
        assert ok(prepare(client, study, "A1"))["attemptId"] == a1["attemptId"]
        assert client.put(f"/api/games/valorant/settings/{SENS}", json={"value": 0.77},
                          headers=workspace(a1)).json()["error"] == "attempt_not_active"
        first = start(client, a1)
        assert client.post(attempt_path(a1) + "/finish", json={**WINDOW, "reason": "cap"}).json()["error"] == "attempt_cap_not_elapsed"
        original = edit(client, a1, "valorant", SENS, 0.77)
    with TestClient(study_app) as client:
        again = start(client, a1)
        assert (first["startedAt"], first["deadlineAt"]) == (again["startedAt"], again["deadlineAt"])
        moment[0] += timedelta(seconds=421)
        tardy = client.put(f"/api/games/valorant/settings/{SENS}", json={"value": 0.9}, headers=workspace(a1))
        assert tardy.status_code == 409 and tardy.json()["error"] == "attempt_not_active"
        ended = finish(client, a1)
        assert ended["status"] == "timed_out"
        assert ended["finishReason"] == "cap" and ended["finishedAt"] == first["deadlineAt"]
        assert finish(client, a1)["finishedAt"] == ended["finishedAt"]
        assert ok(client.get(f"/api/games/valorant/state", headers=workspace(a1)))["values"][SENS]["value"] == 0.77
        carried = ok(prepare(client, study, "A2"))          # a timed-out A1 is a labelled, usable prerequisite
        assert carried["dependency"]["sourceAttemptIds"] == [a1["attemptId"]]
        assert detail(client, carried)["dependency"]["sourceStatus"] == "timed_out"
        assert prepare(client, study, "A2", {"sourceAttemptOverride": "default"}).status_code == 403
        override = ok(prepare(client, study, "A2", {"sourceAttemptOverride": "default", "reason": "Missing A1"}, EXP))
        assert override["dependency"] == {"status": "overridden", "sourceAttemptIds": []}
        start(client, override)
        finish(client, override)
        a3 = ok(prepare(client, study, "A3"))
        start(client, a3)
        finish(client, a3)
        blocked_recovery = prepare(client, study, "A4").json()
        assert blocked_recovery["error"] == "dependency_missing"
        assert blocked_recovery["message"] == "This task is unavailable right now. Ask the experimenter for help."
        assert blocked_recovery["details"] == {"status": "dependency_missing"}
        assert prepare(client, study, "A4", actor=EXP).json()["details"]["reason"] == "volume_change_unavailable"
        a4 = ok(prepare(client, study, "A4", {"reason": "Missing volume", "sourceAttemptOverride": "default"}, EXP))
        start(client, a4)
        finish(client, a4)
        assert detail(client, a4)["score"]["scored"] is False
        assert detail(client, a4)["dependency"]["copiedEvents"] == []
        retry = ok(prepare(client, study, "A1", {"reason": "Second pass"}, EXP))
        assert retry["attemptId"] != a1["attemptId"]
        assert ok(prepare(client, study, "A1", {"reason": "Second pass"}, EXP))["attemptId"] == retry["attemptId"]
        start(client, retry)
        replacement = ok(prepare(client, study, "A1", {"reason": "Facilitator intervened"}, EXP))
        assert replacement["attemptId"] not in {a1["attemptId"], retry["attemptId"]}
        assert ok(client.get(attempt_path(retry)))["status"] == "abandoned"
        assert detail(client, a1)["finalSnapshot"]["values"][SENS] == 0.77
        data = export(client, study)
        original_events = [e for e in data["events"] if e["attempt_id"] == a1["attemptId"]]
        assert sum(e["type"] == "attempt_started" for e in original_events) == 1
        assert sum(e["type"] == "attempt_finished" for e in original_events) == 1
        assert data["attemptDatabases"][a1["attemptId"]]["change_batches"][0]["id"] == original["batchId"]


def test_finish_cancels_model_and_late_draft_does_not_change_score(api, study_app, connected_ollama, fake_model_holder):
    fake_model_holder["model"] = FakeChatModel(delay_s=8)
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    finish(api, a1)
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    finish(api, b1)
    b2 = ok(prepare(api, study, "B2"))
    start(api, b2)
    run = ok(api.post("/api/chat", headers=workspace(b2), json={"game": "cs2", "message": "Explain texture filtering."}))
    finish(api, b2)
    assert ok(api.get(f"/api/chat/runs/{run['runId']}", headers=workspace(b2)))["status"] == "cancelled"
    manager = study_app.state.workspaces
    services = manager.services(manager.workspace(b2["workspaceId"]))
    with closing(services.store.connect()) as conn:
        late = manager.attempt(b2["attemptId"])["finished_at"]
        conn.execute("INSERT INTO proposals(id, game, source, status, created_at, updated_at) "
                     "VALUES ('late', 'cs2', 'ai', 'pending', ?, ?)", (late, late))
    data = export(api, study)
    assert any(e["type"] == "ai_run_cancelled_at_task_end" and e["correlation_id"] == run["runId"] for e in data["events"])
    assert data["attemptDatabases"][b2["attemptId"]]["proposals"][0]["late_after_finish"]
    assert detail(api, b2)["finalSnapshot"]["pendingDrafts"] == []
    assert detail(api, b2)["score"]["finalPoints"] == 2
    assert data["validation"]["reconstruction"][b2["attemptId"]]["matches"]


def test_two_windows_share_start_and_finish_and_experimenter_can_use_history(api):
    study = create(api)
    attempt = ok(prepare(api, study, "A1"))
    path = attempt_path(attempt)

    def repeat(action, window_id, ready):
        body = {"clientWindowId": window_id}
        if action == "finish":
            body["reason"] = "declared"
        ready.wait(timeout=5)
        return [ok(api.post(f"{path}/{action}", json=body)) for _ in range(4)]

    def both_windows(pool, action):
        ready = Barrier(2)
        results = pool.map(lambda window_id: repeat(action, window_id, ready), ["first", "second"])
        return [result for window in results for result in window]

    with ThreadPoolExecutor(max_workers=2) as pool:
        started = both_windows(pool, "start")
        assert len({(result["startedAt"], result["deadlineAt"]) for result in started}) == 1
        assert all(result["status"] == "in_progress" for result in started)
        change = edit(api, attempt, "valorant", SENS, 0.82)
        batch = change["batchId"]
        headers = workspace(attempt, experimenter=True)
        ok(api.post(f"/api/history/{batch}/undo", json={}, headers=headers))
        ok(api.post(f"/api/history/{batch}/restage", headers=headers))
        stopped = both_windows(pool, "finish")
        assert len({result["finishedAt"] for result in stopped}) == 1
        assert all(result["status"] == "completed" for result in stopped)

    data = export(api, study)
    assert [e["type"] for e in data["events"]].count("attempt_started") == 1
    assert [e["type"] for e in data["events"]].count("attempt_finished") == 1
    assert data["validation"]["reconstruction"][attempt["attemptId"]]["matches"]


def test_audit_respects_chat_history_setting(settings, connected_ollama):
    private = replace(settings, store_chat_history=False)
    model = FakeChatModel(delay_s=5)
    app = create_app(build_services(private, model_factory=lambda _: (model, model)))
    with TestClient(app) as client:
        study = create(client)
        a1 = ok(prepare(client, study, "A1"))
        start(client, a1)
        finish(client, a1)
        b1 = ok(prepare(client, study, "B1"))
        start(client, b1)
        prompt = "Private chat text that should not appear in the research export"
        ok(client.post("/api/chat", headers=workspace(b1), json={"game": "cs2", "message": prompt}))
        finish(client, b1)
        response = client.get(f"{STUDIES}/{study['studyId']}/export", headers=EXP)
        data = ok(response)
        assert prompt not in response.text
        assert data["attemptDatabases"][b1["attemptId"]]["chat_messages"] == []
        chat_audit = [loads(row["payload_json"]) for row in data["events"] if row["source"] == "api"]
        assert next(row["body"] for row in chat_audit if row["route"] == "/api/chat") == {"game": "cs2"}


def test_missing_recovery_can_be_marked_unavailable_without_an_attempt(api):
    study = create(api)
    study_path = f"{STUDIES}/{study['studyId']}"
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    edit(api, a1, "valorant", SENS, 0.4)
    finish(api, a1)
    for task_id in ("A2", "A3"):
        attempt = ok(prepare(api, study, task_id))
        start(api, attempt)
        finish(api, attempt)

    assert prepare(api, study, "A4").json()["error"] == "dependency_missing"
    path = f"{study_path}/tasks/A4/unavailable"
    reason = "No Overall Volume change in the exact task."
    assert api.post(path, json={"reason": reason}).status_code == 403
    assert api.post(path, headers=EXP, json={"reason": "  "}).status_code == 422
    recorded = ok(api.post(path, headers=EXP, json={"reason": reason}))
    assert recorded == {"studyId": study["studyId"], "taskId": "A4", "status": "unavailable",
                        "unavailabilityId": recorded["unavailabilityId"], "recordedAt": recorded["recordedAt"],
                        "reason": reason, "priorAttemptId": None}
    assert ok(api.post(path, headers=EXP, json={"reason": reason})) == recorded
    public = ok(api.get(study_path))
    a4 = next(t for t in public["tasks"] if t["taskId"] == "A4")
    assert a4["status"] == "unavailable" and a4["currentAttemptId"] is None and a4["attempts"] == []
    assert reason not in str(public)
    assert prepare(api, study, "A4").json()["error"] == "task_unavailable"
    b1 = ok(prepare(api, study, "B1"))
    assert b1["dependency"]["sourceAttemptIds"] == [a1["attemptId"]]

    data = export(api, study)
    assert data["unavailableTasks"] == [{**recorded, "clearedAt": None}]
    score = next(s for s in data["scores"] if s["taskId"] == "A4")
    assert score["attemptId"] is None and score["scored"] is False
    assert score["status"] == "unavailable" and score["reason"] == "probe_unavailable"
    assert "success" not in score and "finalPoints" not in score
    interventions = [row for row in data["events"] if row["correlation_id"] == recorded["unavailabilityId"]]
    assert len(interventions) == 1 and interventions[0]["type"] == "intervention"
    assert interventions[0]["actor"] == "experimenter"
    assert loads(interventions[0]["payload_json"])["kind"] == "task_unavailable"
    csv_result = api.get(study_path + "/export.csv?table=scores", headers=EXP)
    csv_score = next(s for s in csv.DictReader(io.StringIO(csv_result.text)) if s["taskId"] == "A4")
    assert csv_score["status"] == "unavailable" and csv_score["finalPoints"] == ""
    assert api.post(f"{study_path}/tasks/A3/unavailable", headers=EXP, json={"reason": reason}).status_code == 409

    reopened = ok(prepare(api, study, "A4", {"reason": "Run a default demo", "sourceAttemptOverride": "default"}, EXP))
    assert reopened["status"] == "prepared"
    after = export(api, study)
    assert after["unavailableTasks"][0]["clearedAt"]
    assert not any(s["status"] == "unavailable" for s in after["scores"])


def test_b1_depends_only_on_a1_when_intervening_tasks_are_unavailable_or_abandoned(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    edit(api, a1, "valorant", SENS, 0.45)
    finish(api, a1)
    a2 = ok(prepare(api, study, "A2"))
    start(api, a2)
    a3 = ok(prepare(api, study, "A3", {"reason": "Demo", "sourceAttemptOverride": "default"}, EXP))
    start(api, a3)
    finish(api, a3, "abandoned")

    def unavailable(task_id):
        return ok(api.post(f"{STUDIES}/{study['studyId']}/tasks/{task_id}/unavailable",
                           headers=EXP, json={"reason": "Not administered in this test"}))

    assert unavailable("A2")["priorAttemptId"] == a2["attemptId"]
    assert unavailable("A4")["priorAttemptId"] is None
    assert ok(api.get(attempt_path(a2)))["status"] == "abandoned"
    view = ok(api.get(f"{STUDIES}/{study['studyId']}"))
    assert [task["status"] for task in view["tasks"][:4]] == ["completed", "unavailable", "abandoned", "unavailable"]
    b1 = ok(prepare(api, study, "B1"))
    assert b1["dependency"]["sourceAttemptIds"] == [a1["attemptId"]]
    assert get_values(api, "valorant", workspace(b1, experimenter=True))[SENS]["value"] == 0.45


def test_export_reports_merged_and_quiet_ai_pending_time(api, study_app, monkeypatch):
    base = datetime.fromisoformat(now_iso())
    clock = [base]
    monkeypatch.setattr(repository, "clock", lambda: clock[0])

    def time_at(seconds):
        return repository.stamp(base + timedelta(seconds=seconds))

    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    finish(api, a1)
    b1 = ok(prepare(api, study, "B1"))
    clock[0] = base + timedelta(seconds=1)
    start(api, b1)
    manager = study_app.state.workspaces
    services = manager.services(manager.workspace(b1["workspaceId"]))
    with closing(services.store.connect()) as conn:
        conn.executemany(
            "INSERT INTO agent_runs(id, game, status, mode, started_at, finished_at) VALUES (?, 'cs2', 'completed', 'local', ?, ?)",
            [(f"rehearsal-{left}", time_at(left), time_at(right)) for left, right in [(1, 7), (4, 10), (11, 15)]],
        )

    clock[0] = base + timedelta(seconds=8)
    ok(api.post("/api/study/events", headers=workspace(b1), json={"events": [{
        "clientEventId": "navigation-during-ai", "workspaceId": b1["workspaceId"], "clientTs": time_at(4),
        "type": "menu_navigated", "payload": {"tabId": "audio"},
    }]}))
    clock[0] = base + timedelta(seconds=9)
    ok(api.get("/api/games/cs2/search?q=volume", headers=workspace(b1)))
    clock[0] = base + timedelta(seconds=13)
    ok(api.get("/api/games/cs2/search?q=volume", headers=workspace(b1, experimenter=True)))
    clock[0] = base + timedelta(seconds=20)
    finish(api, b1)
    view = next(a for a in export(api, study)["attempts"] if a["taskId"] == "B1")
    timing = view["aiTiming"]
    assert timing["derived"] is True
    assert timing["aiPendingMs"] == 13000
    assert timing["aiPendingWithoutParticipantEventsMs"] == 4000
    assert [i["participantEventCount"] for i in timing["intervals"]] == [2, 0]
    csv_result = api.get(f"{STUDIES}/{study['studyId']}/export.csv?table=attempts", headers=EXP)
    csv_attempt = next(a for a in csv.DictReader(io.StringIO(csv_result.text)) if a["taskId"] == "B1")
    assert csv_attempt["aiPendingMs"] == "13000" and csv_attempt["aiPendingWithoutParticipantEventsMs"] == "4000"
