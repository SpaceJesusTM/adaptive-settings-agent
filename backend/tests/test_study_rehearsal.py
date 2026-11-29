from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_scripted_rehearsal_cli_writes_valid_export_using_disposable_db(tmp_path):
    output = tmp_path / "study rehearsal" / "export.json"
    configured_db = tmp_path / "developer.db"
    process = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "study_rehearsal.py"), "--out", str(output)],
        cwd=tmp_path,
        env={**os.environ, "CSC2524_DB_PATH": str(configured_db), "OLLAMA_BASE_URL": "http://127.0.0.1:1"},
        capture_output=True, text=True, timeout=30,
    )

    assert process.returncode == 0, process.stdout + process.stderr
    assert "[PASS] Scripted rehearsal completed 8 tasks and reconstructed 8 committed snapshots." in process.stdout
    assert not configured_db.exists()
    data = json.loads(output.read_text(encoding="utf-8"))
    # The study now carries `dataKind` from creation (was a post-hoc "scripted_rehearsal" manifest label).
    assert data["manifest"]["dataKind"] == data["study"]["dataKind"] == "simulated_rehearsal"
    assert data["study"]["participantId"] == "SCRIPTED-REHEARSAL"
    assert len(data["attempts"]) == len(data["validation"]["reconstruction"]) == 8
    assert len(data["snapshots"]) == 16
    assert all(row["matches"] for row in data["validation"]["reconstruction"].values())
    assert all(not tables["agent_runs"] for tables in data["attemptDatabases"].values())
    assert data["unavailableTasks"] == []


def test_independent_verifier_joins_partial_applies_when_large_receipt_body_is_omitted():
    proposals = runpy.run_path(str(ROOT / "scripts" / "verify_study_export.py"))["proposals"]
    items = [
        {"id": item, "proposal_id": "proposal", "setting_id": setting, "status": "applied",
         "proposed_value_json": "1", "baseline_value_json": "0", "status_reason": None,
         "edited_value_json": None, "why": None, "tradeoff": None, "based_on": None}
        for item, setting in (("first", "setting-1"), ("second", "setting-2"))
    ]
    db = {
        "proposals": [{"id": "proposal", "status": "applied", "source": "rules", "run_id": None,
                       "applied_batch_id": "second-batch"}],
        "proposal_items": items,
        "change_batches": [{"id": f"{item}-batch", "proposal_id": "proposal"} for item in ("first", "second")],
    }
    changes = [
        {"id": item["id"] + "-event", "batch_id": item["id"] + "-batch",
         "setting_id": item["setting_id"], "new_value_json": "1"} for item in items
    ]
    audit = [
        ({}, {"route": "/api/proposals/proposal/apply", "httpStatus": 200, "body": {"itemIds": [item["id"]]},
              "response": {"omitted": "body_too_large"}, "changeBatchIds": [item["id"] + "-batch"]})
        for item in items
    ]

    verified = proposals(db, changes, audit)
    assert [item["appliedEventId"] for item in verified[0]["items"]] == ["first-event", "second-event"]


def test_independent_verifier_scopes_registry_events_to_exported_study(tmp_path):
    db_root = tmp_path / "shared"
    exports = [tmp_path / f"{label}.json" for label in ("first", "second")]
    env = {**os.environ, "OLLAMA_MODEL": "", "CSC2524_DB_PATH": str(db_root / "developer.db"),
           "PYTHONUTF8": "1"}
    for export in exports:
        process = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "study_rehearsal.py"),
             "--out", str(export), "--keep-db", str(db_root)],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        assert process.returncode == 0, process.stdout + process.stderr

    for export in exports:
        process = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "verify_study_export.py"),
             str(export), str(db_root), "--source", str(ROOT)],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        report = json.loads(process.stdout)
        assert report["studyDbCompared"] is True
        assert report["errors"] == []

    incomplete = json.loads(exports[0].read_text(encoding="utf-8"))
    incomplete["events"].pop(0)
    exports[0].write_text(json.dumps(incomplete), encoding="utf-8")
    process = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_study_export.py"),
         str(exports[0]), str(db_root), "--source", str(ROOT)],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert process.returncode == 1, process.stdout + process.stderr
    assert "Exported study event rows differ from study.db" in json.loads(process.stdout)["errors"]
