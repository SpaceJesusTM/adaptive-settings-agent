"""F3 export and telemetry fixes: data kind, build identity, automatic-activity actor, proposal ledger."""
from __future__ import annotations

import csv
import io
import subprocess
from contextlib import closing
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.study import repository, workspaces
from app.study.workspaces import WorkspaceManager

from .test_acceptance_stress import (  # noqa: F401  (fixtures are re-exported for pytest)
    CS_VOL, EXP, SENS, STUDIES, VSYNC, MSAA, PARTICLE, acc_app, api, apath, clock, create, detail, edit, export, finish,
    ok, prepare, reach, start, ws,
)

RADAR = "cs2.game.radar_rotating"


def rows(api, study, table):
    text = api.get(f"{STUDIES}/{study['studyId']}/export.csv", params={"table": table}, headers=EXP).text
    return list(csv.DictReader(io.StringIO(text)))


# ------------------------------------------------------------------------------------ data kind


@pytest.mark.parametrize("kind", ["participant", "simulated_rehearsal", "developer"])
def test_data_kind_is_set_at_creation_and_reaches_manifest_study_view_and_every_csv_row(api, kind):
    study = ok(api.post(STUDIES, json={"participantId": "K1", "dataKind": kind}, headers=EXP))
    assert study["dataKind"] == kind
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    edit(api, a1, "valorant", SENS, 0.4)
    finish(api, a1)
    data = export(api, study)
    assert data["manifest"]["dataKind"] == data["study"]["dataKind"] == kind
    assert [s["dataKind"] for s in ok(api.get(STUDIES, headers=EXP)) if s["studyId"] == study["studyId"]] == [kind]
    for table in ("attempts", "events", "scores", "proposalLedger"):
        csv_rows = rows(api, study, table)
        assert {r["dataKind"] for r in csv_rows} <= {kind}
        if table != "proposalLedger":
            assert csv_rows and all(r["dataKind"] == kind for r in csv_rows)


def test_data_kind_defaults_to_participant_and_rejects_unknown_values(api):
    assert create(api)["dataKind"] == "participant"
    assert api.post(STUDIES, json={"participantId": "K2", "dataKind": "real"}, headers=EXP).status_code == 422


def test_rehearsal_scripts_create_simulated_rehearsal_studies():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "scripts"
    for name in ("study_rehearsal.py", "study_model_rehearsal.py"):
        assert '"dataKind": "simulated_rehearsal"' in (root / name).read_text(encoding="utf-8")


# --------------------------------------------------------------------------------- build identity


def _identity(tmp_path):
    return WorkspaceManager.build_identity(SimpleNamespace(default=SimpleNamespace(settings=SimpleNamespace(project_root=tmp_path))))


def test_build_identity_falls_back_from_git_to_env_to_build_info_to_unknown(tmp_path, monkeypatch):
    def no_git(*_a, **_k):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(workspaces.subprocess, "run", no_git)
    monkeypatch.delenv("GAMEPLAN_BUILD_ID", raising=False)
    assert _identity(tmp_path) == ("unknown", "unknown")
    (tmp_path / "BUILD_INFO").write_text("abc123 snapshot\nextra\n", encoding="utf-8")
    assert _identity(tmp_path) == ("abc123 snapshot", "file:BUILD_INFO")
    monkeypatch.setenv("GAMEPLAN_BUILD_ID", "env-build-7")
    assert _identity(tmp_path) == ("env-build-7", "env:GAMEPLAN_BUILD_ID")
    monkeypatch.setattr(workspaces.subprocess, "run",
                        lambda *_a, **_k: SimpleNamespace(stdout="deadbeef\n"))
    assert _identity(tmp_path) == ("deadbeef", "git")


def test_manifest_records_the_build_source_at_creation_and_export(api, monkeypatch):
    monkeypatch.setattr(workspaces.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no git")))
    monkeypatch.setenv("GAMEPLAN_BUILD_ID", "snap-1")
    data = export(api, create(api))
    assert data["manifest"]["gitCommit"] == data["manifest"]["gitCommitAtExport"] == "snap-1"
    assert data["manifest"]["buildSource"] == data["manifest"]["buildSourceAtExport"] == "env:GAMEPLAN_BUILD_ID"


# ------------------------------------------------------------------------- automatic activity actor


def test_requests_marked_auto_are_system_client_auto_and_participant_ones_are_unchanged(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    path = f"/api/games/valorant/settings/{SENS}"
    ok(api.put(path, json={"value": 0.3}, headers=ws(a1)))
    ok(api.put(path, json={"value": 0.5}, headers={**ws(a1), "X-GamePlan-Initiator": "auto"}))
    event = {"clientEventId": uuid4().hex, "workspaceId": a1["workspaceId"], "type": "review_tray_opened",
             "clientTs": repository.stamp(), "payload": {"pendingCount": 0}, "initiator": "auto"}
    manual = {**event, "clientEventId": uuid4().hex, "initiator": None}
    ok(api.post("/api/study/events", headers=ws(a1), json={"events": [event, manual]}))
    finish(api, a1)
    events = [e for e in export(api, study)["events"] if e["attempt_id"] == a1["attemptId"]]
    api_rows = [e for e in events if e["type"] == "api_request"]
    assert [(e["actor"], e["source"]) for e in api_rows] == [("participant", "api"), ("system", "client_auto")]
    ui_rows = [e for e in events if e["type"] == "review_tray_opened"]
    assert sorted((e["actor"], e["source"]) for e in ui_rows) == [("participant", "ui"), ("system", "client_auto")]


def test_auto_activity_does_not_count_as_participant_activity_for_ai_timing(api, acc_app, clock):
    from app.study.export import derived_ai_timing

    attempt = {"startedAt": "2026-11-29T10:00:00.000+00:00", "finishedAt": "2026-11-29T10:10:00.000+00:00"}
    runs = [{"started_at": "2026-11-29T10:01:00.000+00:00", "finished_at": "2026-11-29T10:02:00.000+00:00"}]
    inside = {"ts_utc": "2026-11-29T10:01:30.000+00:00", "client_ts": None, "source": "api", "actor": "participant"}
    auto = {**inside, "actor": "system", "source": "client_auto"}
    assert derived_ai_timing(attempt, runs, [inside], "x")["aiPendingWithoutParticipantEventsMs"] == 0
    assert derived_ai_timing(attempt, runs, [auto], "x")["aiPendingWithoutParticipantEventsMs"] == 60_000


# ----------------------------------------------------------------------------------- proposal ledger


def _b2_attempt(api, study):
    reach(api, study, "B2")
    attempt = ok(prepare(api, study, "B2"))
    start(api, attempt)
    return attempt


def _stage(api, attempt, items, game="cs2"):
    return ok(api.post("/api/proposals", headers=ws(attempt), json={
        "game": game, "source": "rules", "items": [{"settingId": s, "proposedValue": v, "why": "test"} for s, v in items]}))


def test_every_proposal_item_gets_one_normalized_disposition(api, acc_app):
    study = create(api)
    b2 = _b2_attempt(api, study)
    proposal = _stage(api, b2, [(RADAR, "0"), (CS_VOL, 0.4), (VSYNC, "0"), (PARTICLE, "0"), (MSAA, "0")])
    assert [i["status"] for i in proposal["items"]] == ["pending"] * 5
    radar, volume, vsync, particle, msaa = (i["id"] for i in proposal["items"])
    patch = lambda item, value: ok(api.patch(f"/api/proposals/{proposal['id']}/items/{item}", headers=ws(b2), json={"value": value}))
    patch(volume, 0.55)                         # edited to a different value
    patch(vsync, "1")                           # edited away and back to the proposed value
    patch(vsync, "0")
    ok(api.post(f"/api/proposals/{proposal['id']}/reject", headers=ws(b2), json={"itemIds": [particle]}))
    ok(api.post(f"/api/proposals/{proposal['id']}/apply", headers=ws(b2),
                json={"itemIds": [radar, volume, vsync], "idempotencyKey": "f3-apply"}))
    untouched = _stage(api, b2, [("cs2.game.telemetry_ping", "2")])
    finish(api, b2)

    data = export(api, study)
    ledger = {r["itemId"]: r for r in data["proposalLedger"] if r["attemptId"] == b2["attemptId"]}
    assert {i: ledger[i]["disposition"] for i in (radar, volume, vsync, particle, msaa)} == {
        radar: "accepted_unchanged", volume: "edited_then_accepted", vsync: "accepted_unchanged",
        particle: "rejected", msaa: "deselected"}
    assert ledger[untouched["items"][0]["id"]]["disposition"] == "unresolved_at_finish"
    assert (ledger[volume]["proposedValue"], ledger[volume]["editedValue"], ledger[volume]["committedValue"]) == (0.4, 0.55, 0.55)
    assert ledger[vsync]["editedButUnchanged"] is True and ledger[vsync]["editCount"] == 2
    assert ledger[vsync]["editedValue"] is None and ledger[vsync]["committedValue"] == "0"
    assert ledger[radar]["editedButUnchanged"] is False and ledger[radar]["editCount"] == 0
    assert ledger[volume]["appliedBatchId"] and ledger[volume]["changeEventId"]
    assert ledger[msaa]["deselectedAtApply"] is True and ledger[msaa]["committedValue"] is None
    assert all(r["dataKind"] == "participant" and r["taskId"] == "B2" for r in ledger.values())

    table = {r["itemId"]: r for r in rows(api, study, "proposalLedger")}
    assert table[volume]["disposition"] == "edited_then_accepted" and table[vsync]["editedButUnchanged"] == "True"


def test_proposal_created_after_finish_is_late_after_finish_in_the_ledger(api, acc_app):
    study = create(api)
    b2 = _b2_attempt(api, study)
    edit(api, b2, "cs2", VSYNC, "0")
    finish(api, b2)
    manager = acc_app.state.workspaces
    services = manager.services(manager.workspace(b2["workspaceId"]))
    finished_at = manager.attempt(b2["attemptId"])["finished_at"]
    late = (datetime.fromisoformat(finished_at) + timedelta(seconds=5)).isoformat(timespec="milliseconds")
    with closing(services.store.connect()) as conn:
        conn.execute("INSERT INTO proposals(id, game, source, status, created_at, updated_at) "
                     "VALUES ('late-ai', 'cs2', 'ai', 'pending', ?, ?)", (late, late))
        conn.execute("INSERT INTO proposal_items(id, proposal_id, position, setting_id, baseline_value_json, baseline_revision, "
                     "proposed_value_json, status) VALUES ('late-item', 'late-ai', 0, ?, '\"1\"', 0, '\"0\"', 'pending')", (PARTICLE,))
    ledger = [r for r in export(api, study)["proposalLedger"] if r["itemId"] == "late-item"]
    assert [(r["disposition"], r["lateAfterFinish"]) for r in ledger] == [("late_after_finish", True)]
