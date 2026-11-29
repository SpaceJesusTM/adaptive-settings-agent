"""Untimed committed fixtures and narrowly scoped evidence transfer."""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

from ..catalog.loader import value_in_domain
from ..domain.crosshair import sync_active_profile_tx
from ..domain.db import dumps, loads, new_id, write_tx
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


def initialize(services, task, rules, carried, history, at):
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

    with closing(store.connect()) as conn:
        for expected_game, values in expected.items():
            actual = committed_values(conn, expected_game)
            if actual != values:
                mismatch = sorted(sid for sid in actual.keys() | values.keys() if actual.get(sid) != values.get(sid))
                raise ValueError(f"Committed study fixture verification failed: {mismatch}")
        return expected[game], change_cursor(conn), copied
