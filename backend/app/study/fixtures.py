"""Untimed committed fixtures and narrowly scoped evidence transfer."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..catalog.loader import value_in_domain
from ..domain.crosshair import sync_active_profile_tx
from ..domain.db import dumps, loads, new_id, write_tx
from ..domain.observations import STUDY_INSPECTION_KIND
from ..domain.scenarios import reset
from ..domain.values import normalize_value, values_equal

MANUAL_SOURCES = {"manual", "manual_batch", "preset"}
RECOVERY_SOURCES = MANUAL_SOURCES | {"ai_applied", "fallback_applied", "rule_applied", "history_applied", "undo"}


def load_definitions(project_root: Path, registry):
    path = project_root / "data" / "study"
    protocol = loads((path / "protocol_v1.json").read_text(encoding="utf-8"))
    rubric = loads((path / "rubric_v1.json").read_text(encoding="utf-8"))
    for task in protocol["tasks"]:
        rules = rubric["tasks"][task["taskId"]]
        values = {sid: [value] for sid, value in rules.get("seeds", {}).items()}
        for item in rules.get("criteria", []):
            values.setdefault(item["settingId"], []).extend(item["full"] + item["partial"])
        if sid := rules.get("recoverySettingId"):
            values.setdefault(sid, [])
        for sid, candidates in values.items():
            setting = registry.setting(task["game"], sid)
            if setting is None or setting.controlType == "preset":
                raise ValueError(f"Unsupported study setting: {sid}")
            for value in candidates:
                if not value_in_domain(setting, value) or not values_equal(normalize_value(setting, value, strict=True), value):
                    raise ValueError(f"Unsupported study value for {sid}: {value!r}")
    return protocol, rubric


def committed_values(conn, game):
    return {r["setting_id"]: loads(r["value_json"]) for r in conn.execute(
        "SELECT setting_id, value_json FROM setting_values WHERE game = ? ORDER BY setting_id", (game,)
    )}


def change_cursor(conn):
    return int(conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM change_events").fetchone()[0])


def changes_between(conn, after, through):
    return [dict(r) for r in conn.execute(
        "SELECT e.rowid AS change_rowid, e.*, b.source, b.label, b.undoes_batch_id, b.undone_by_batch_id "
        "FROM change_events e JOIN change_batches b ON b.id = e.batch_id "
        "WHERE e.rowid > ? AND e.rowid <= ? ORDER BY e.rowid",
        (after, through),
    )]


def capture_final(store, game, finish_at):
    with closing(store.connect()) as conn:
        conn.execute("BEGIN")
        values = committed_values(conn, game)
        cursor = change_cursor(conn)
        proposal_cursor = conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM proposals").fetchone()[0]
        drafts = [
            {"proposal": dict(row), "items": [dict(item) for item in conn.execute(
                "SELECT * FROM proposal_items WHERE proposal_id = ? AND status = 'pending' ORDER BY position",
                (row["id"],)
            )]}
            for row in conn.execute(
                "SELECT * FROM proposals WHERE status = 'pending' AND game = ? AND created_at <= ? ORDER BY rowid",
                (game, finish_at),
            )
        ]
    return values, cursor, proposal_cursor, drafts


def copy_events(conn, events, session_id):
    """Copy genuine batches with local IDs, dropping unrelated rows and foreign references."""
    batch_ids = {e["batch_id"]: new_id("bat") for e in events}
    already_copied = set()
    mapping = []
    for event in events:
        source_batch = event["batch_id"]
        batch_id = batch_ids[source_batch]
        if batch_id not in already_copied:
            conn.execute(
                "INSERT INTO change_batches(id, game, source, label, session_id, undoes_batch_id, "
                "undone_by_batch_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (batch_id, event["game"], event["source"], event["label"], session_id,
                 batch_ids.get(event["undoes_batch_id"]), batch_ids.get(event["undone_by_batch_id"]),
                 event["created_at"]),
            )
            already_copied.add(batch_id)
        event_id = new_id("evt")
        conn.execute(
            "INSERT INTO change_events(id, batch_id, game, setting_id, old_value_json, new_value_json, "
            "revision_after, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (event_id, batch_id, event["game"], event["setting_id"], event["old_value_json"],
             event["new_value_json"], event["revision_after"], event["created_at"]),
        )
        mapping.append({"eventId": event_id, "batchId": batch_id,
                        "sourceEventId": event["id"], "sourceBatchId": source_batch})
    return mapping


TASK_BOUNDARY_KEY = "study_task_boundary"


def record_task_boundary(conn, task, mapping):
    """Mark copied prerequisite batches so recovery can refer to the whole preceding task."""
    if not mapping:
        return
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
        (TASK_BOUNDARY_KEY, dumps({
            "sourceTaskId": task["dependency"]["taskId"], "rule": task["dependency"]["rule"],
            "batchIds": list(dict.fromkeys(m["batchId"] for m in mapping)),
            "sourceBatchIds": list(dict.fromkeys(m["sourceBatchId"] for m in mapping)),
        })),
    )


def copy_study_inspections(conn, store, session_id, repo, source):
    """Snapshot only deliberate UI inspections from the selected A1 (completed, timed out, or an explicit override)."""
    if (source["task_id"] != "A1" or source["game"] != "valorant" or source["status"] == "prepared"
            or not source["started_at"] or not source["finished_at"]):
        return
    start = datetime.fromisoformat(source["started_at"])
    finish = datetime.fromisoformat(source["finished_at"])
    grouped = {}
    for event in repo.rows(
        "SELECT event_id, setting_id, ts_utc, client_ts, payload_json FROM study_events "
        "WHERE study_id = ? AND task_id = 'A1' AND attempt_id = ? AND workspace_id = ? "
        "AND game = 'valorant' AND actor = 'participant' AND source = 'ui' AND type = 'setting_inspected' "
        "AND ts_utc >= ? AND seq > (SELECT seq FROM study_events WHERE attempt_id = ? "
        "AND source = 'lifecycle' AND type = 'attempt_started') ORDER BY seq",
        (source["study_id"], source["attempt_id"], source["attempt_id"], source["started_at"], source["attempt_id"]),
    ):
        method = loads(event["payload_json"]).get("method")
        setting = store.registry.setting(source["game"], event["setting_id"])
        if method not in ("label_click", "ask_details") or not setting or setting.controlType == "preset":
            continue
        received = datetime.fromisoformat(event["ts_utc"])
        if received > finish:
            try:
                clicked = datetime.fromisoformat(event["client_ts"] or "")
            except ValueError:
                clicked = None
            if clicked is not None and clicked.tzinfo is not None:
                if not start <= clicked <= finish:
                    continue
            elif received > finish + timedelta(seconds=1):
                continue
        grouped.setdefault(setting.id, []).append({
            "eventId": event["event_id"], "observedAt": event["ts_utc"], "clientTs": event["client_ts"],
        })
    for setting_id, events in grouped.items():
        conn.execute(
            "INSERT INTO evidence(id, kind, game, setting_id, detail, session_id, created_at) VALUES (?,?,?,?,?,?,?)",
            (new_id("evd"), STUDY_INSPECTION_KIND, source["game"], setting_id,
             dumps({"sourceAttemptId": source["attempt_id"], "sourceStatus": source["status"],
                    "sourceEvents": events, "count": len(events)}),
             session_id, events[-1]["observedAt"]),
        )


def initialize(services, task, rules, carried, history, at, *, inspection_source=None):
    store = services.store
    settings = services.settings
    reset(store, settings.scenario_dir, settings.backup_dir, task["scenario"], backup=False)
    game = task["game"]
    with closing(store.connect()) as conn, write_tx(conn):
        session = store.update_session(conn, selectedGame=game, condition=task["condition"])
        expected: dict[str, dict[str, Any]] = {g: committed_values(conn, g) for g in store.registry.games}
        for source_game, values in carried.items():
            expected[source_game].update(values)
        expected[game].update(rules.get("seeds", {}))
        revisions = {(e["game"], e["setting_id"]): e["revision_after"] for e in history}
        for expected_game, values in expected.items():
            for sid, value in values.items():
                setting = store.require_setting(expected_game, sid)
                normal = normalize_value(setting, value, strict=True)
                if not values_equal(value, normal):
                    raise ValueError(f"Study initialization would change the value of {sid}")
                conn.execute(
                    "UPDATE setting_values SET value_json = ?, revision = ?, updated_at = ? "
                    "WHERE game = ? AND setting_id = ?",
                    (dumps(value), revisions.get((expected_game, sid), 0), at, expected_game, sid),
                )
        sync_active_profile_tx(store, conn)
        copied = copy_events(conn, history, session["sessionId"])
        record_task_boundary(conn, task, copied)
        if inspection_source is not None:
            copy_study_inspections(conn, store, session["sessionId"], *inspection_source)

    with closing(store.connect()) as conn:
        for expected_game, values in expected.items():
            actual = committed_values(conn, expected_game)
            if actual != values:
                mismatch = sorted(sid for sid in actual.keys() | values.keys() if actual.get(sid) != values.get(sid))
                raise ValueError(f"Committed study fixture verification failed: {mismatch}")
        return expected[game], change_cursor(conn), copied
