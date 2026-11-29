"""Research export, committed-state replay, and derived AI timing."""
from __future__ import annotations

import csv
import io
from contextlib import closing
from datetime import datetime

from ..domain.db import loads
from ..domain.scenarios import ALL_TABLES
from ..domain.values import values_equal
from .repository import stamp, unpack_snapshot, unpack_unavailability
from .workspaces import Workspace

CSV_FIELDS = {
    "attempts": ("attemptId", "studyId", "taskId", "game", "condition", "status", "createdAt", "startedAt",
                 "deadlineAt", "finishedAt", "finishReason", "restartReason", "createdBy", "elapsedMs",
                 "dependencyStatus", "sourceAttemptIds", "sourceStatus", "aiPendingMs", "aiPendingWithoutParticipantEventsMs"),
    "events": ("seq", "event_id", "ts_utc", "study_id", "task_id", "attempt_id", "workspace_id", "client_window_id",
               "game", "condition", "actor", "source", "type", "correlation_id", "setting_id", "before_json",
               "after_json", "payload_json", "client_ts", "client_event_id"),
    "scores": ("attemptId", "studyId", "taskId", "rubricVersion", "kind", "status", "scored", "reason",
               "unavailabilityId", "maxPoints",
               "initialPoints", "finalPoints", "initialPercent", "finalPercent", "pointGain", "initialFullCount",
               "initialPartialCount", "fullCount",
               "partialCount", "success", "sourceStatus", "experimenterAssisted", "method", "methodActor", "criteria", "finalChanges", "protectedSettingViolations",
               "processViolations", "unintendedFinalChanges"),
}


def reconstruct_committed(initial, final, change_events, game):
    """Replay the in-task rowid range, verifying the chain and final committed settings."""
    reconstructed = dict(initial["values"])
    issues = []
    for event in sorted(change_events, key=lambda event: event["change_rowid"]):
        if event["game"] != game or not initial["changeRowId"] < event["change_rowid"] <= final["changeRowId"]:
            continue
        sid = event["setting_id"]
        expected = loads(event["old_value_json"])
        if sid not in reconstructed or not values_equal(reconstructed[sid], expected):
            issues.append({"eventId": event["id"], "settingId": sid, "expectedBefore": expected,
                           "replayedBefore": reconstructed.get(sid)})
        reconstructed[sid] = loads(event["new_value_json"])
    values = final["values"]
    differences = [
        {"settingId": sid, "replayed": reconstructed.get(sid), "final": values.get(sid)}
        for sid in sorted(values.keys() | reconstructed.keys())
        if sid not in values or sid not in reconstructed or not values_equal(values[sid], reconstructed[sid])
    ]
    return {"matches": not issues and not differences, "differences": differences, "eventChainIssues": issues}


def time_ms(start, end):
    return round((end - start).total_seconds() * 1000)


def parse_time(value):
    if not value:
        return None
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return None
    return instant if instant.tzinfo else None


def derived_ai_timing(attempt, runs, events, exported_at):
    start = parse_time(attempt["startedAt"])
    if start is None:
        return {"derived": True, "aiPendingMs": 0, "aiPendingWithoutParticipantEventsMs": 0, "intervals": []}
    finish = parse_time(attempt["finishedAt"] or exported_at)
    intervals = []
    for run in runs:
        left = max(start, parse_time(run["started_at"]))
        right = min(finish, parse_time(run["finished_at"]) or finish)
        if left < right:
            intervals.append((left, right))
    merged = []
    for left, right in sorted(intervals):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))

    activity_times = []
    for event in events:
        if event["actor"] != "participant" or event["source"] not in {"ui", "api"}:
            continue
        client = parse_time(event["client_ts"]) if event["source"] == "ui" else None
        received = parse_time(event["ts_utc"])
        event_time = client if client and start <= client <= min(finish, received) else received
        activity_times.append(event_time)
    annotated = [
        {"startedAt": stamp(left), "finishedAt": stamp(right), "durationMs": time_ms(left, right),
         "participantEventCount": sum(left < ts < right for ts in activity_times)}
        for left, right in merged
    ]
    return {
        "derived": True, "aiPendingMs": sum(i["durationMs"] for i in annotated),
        "aiPendingWithoutParticipantEventsMs": sum(i["durationMs"] for i in annotated if not i["participantEventCount"]),
        "intervals": annotated,
    }


def _workspace_tables(manager, workspace, finished_at, proposal_cursor=None):
    services = manager.services(workspace)
    tables = {}
    with closing(services.store.connect()) as conn:
        conn.execute("BEGIN")
        for name in ALL_TABLES:
            columns = {"change_events": "rowid AS change_rowid, *", "proposals": "rowid AS proposal_rowid, *"}.get(name, "*")
            tables[name] = [dict(r) for r in conn.execute(f"SELECT {columns} FROM {name} ORDER BY rowid")]
    for proposal in tables["proposals"]:
        proposal["late_after_finish"] = bool(finished_at and (
            proposal["created_at"] > finished_at
            or (proposal_cursor is not None and proposal["proposal_rowid"] > proposal_cursor)
        ))
    if not services.settings.store_chat_history:
        tables["chat_messages"] = []
        for run in tables["agent_runs"]:
            result = loads(run["result_json"], {})
            run["goal_excerpt"] = None
            run["tool_calls_json"] = None
            run["validation_json"] = None
            run["result_json"] = None
            run["provenance"] = (result or {}).get("provenance")
    return tables


def export_study(manager, study_id):
    study = manager.study(study_id)
    at = stamp()
    params = (study_id,)
    with manager.repo.connect() as conn:
        conn.execute("BEGIN")
        attempts = conn.execute("SELECT * FROM attempts WHERE study_id=? ORDER BY rowid", params).fetchall()
        events = [dict(r) for r in conn.execute("SELECT * FROM study_events WHERE study_id=? ORDER BY seq", params)]
        snapshots = [unpack_snapshot(r) for r in conn.execute(
            "SELECT s.* FROM snapshots s JOIN attempts a USING (attempt_id) WHERE a.study_id=? ORDER BY s.rowid", params
        )]
        scores = [
            {"attemptId": r["attempt_id"], "studyId": study_id, "taskId": r["task_id"],
             "rubricVersion": r["rubric_version"], "status": r["status"], **loads(r["score_json"])}
            for r in conn.execute(
                "SELECT s.*, a.task_id, a.status FROM scores s JOIN attempts a USING (attempt_id) WHERE a.study_id=? "
                "ORDER BY s.rowid", params
            )
        ]
        unavailability = [
            {**unpack_unavailability(r), "clearedAt": r["cleared_at"]}
            for r in conn.execute("SELECT * FROM task_unavailability WHERE study_id=? ORDER BY rowid", params)
        ]
        notes = [dict(r) for r in conn.execute("SELECT * FROM notes WHERE study_id=? ORDER BY rowid", params)]
        assessments = [dict(r) for r in conn.execute("SELECT * FROM assessments WHERE study_id=? ORDER BY rowid", params)]
    scores.extend(
        {"attemptId": None, "studyId": study_id, "taskId": decision["taskId"],
         "rubricVersion": manager.rubric["version"], "kind": manager.task(decision["taskId"])["kind"],
         "status": "unavailable", "scored": False, "reason": "probe_unavailable",
         "unavailabilityId": decision["unavailabilityId"]}
        for decision in unavailability if decision["clearedAt"] is None
    )
    for assessment in assessments:
        assessment["responses"] = loads(assessment.pop("responses_json"))

    attempt_views, dependencies, databases, validation = [], {}, {}, {}
    proposal_cursors = {
        event["attempt_id"]: loads(event["payload_json"]).get("proposalRowIdAtFinish")
        for event in events if event["source"] == "lifecycle" and event["type"] == "attempt_finished"
    }
    by_attempt = {}
    for snapshot in snapshots:
        by_attempt.setdefault(snapshot["attemptId"], {})[snapshot["phase"]] = snapshot
    for attempt in attempts:
        workspace = Workspace.from_attempt(attempt)
        attempt_id = workspace.id
        tables = _workspace_tables(manager, workspace, attempt["finished_at"], proposal_cursors.get(attempt_id))
        databases[attempt_id] = tables
        dependencies[attempt_id] = loads(attempt["dependency_json"])
        view = manager.attempt_view(attempt, experimenter=True)
        view.pop("serverNow")
        start, end = parse_time(attempt["started_at"]), parse_time(attempt["finished_at"])
        view.update(createdAt=attempt["created_at"], restartReason=attempt["restart_reason"], createdBy=attempt["created_by"],
                    elapsedMs=time_ms(start, end) if start and end else None,
                    aiTiming=derived_ai_timing(view, tables["agent_runs"], [e for e in events if e["attempt_id"] == attempt_id], at))
        attempt_views.append(view)
        pair = by_attempt[attempt_id]
        validation[attempt_id] = (
            reconstruct_committed(pair["initial"], pair["final"], tables["change_events"], workspace.game)
            if "final" in pair else None
        )

    manifest = loads(study["manifest_json"])
    current = manager.manifest()
    manifest.update(format="gameplan-study", exportVersion="v1", exportedAt=at, gitCommitAtExport=current["gitCommit"],
                    definitionHashesAtExport=current["definitionHashes"])
    free_workspace = Workspace(study_id)
    free_path = manager.root / study_id / "study-free.db"
    return {
        "manifest": manifest, "protocol": manager.protocol,
        "study": {"studyId": study_id, "participantId": study["participant_id"],
                  "protocolVersion": study["protocol_version"], "createdAt": study["created_at"],
                  "freeWorkspaceId": free_workspace.id},
        "attempts": attempt_views, "dependencies": dependencies, "snapshots": snapshots, "scores": scores,
        "unavailableTasks": unavailability,
        "events": events, "attemptDatabases": databases, "notes": notes, "assessments": assessments,
        "freeWorkspaceDatabase": _workspace_tables(manager, free_workspace, None) if free_path.is_file() else None,
        "validation": {"reconstruction": validation},
    }


def export_csv(export, table):
    from ..domain.db import dumps

    rows = export[table]
    if table == "attempts":
        rows = [
            {**row, **row["aiTiming"], "dependencyStatus": export["dependencies"][row["attemptId"]]["status"],
             "sourceAttemptIds": export["dependencies"][row["attemptId"]]["sourceAttemptIds"],
             "sourceStatus": export["dependencies"][row["attemptId"]].get("sourceStatus")}
            for row in rows
        ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS[table])
    writer.writeheader()
    for row in rows:
        cells = {}
        for key in writer.fieldnames:
            value = row.get(key)
            if isinstance(value, (dict, list)):
                value = dumps(value)
            # Neutralize spreadsheet formulas in participant- or experimenter-supplied scalar text.
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            cells[key] = value
        writer.writerow(cells)
    return output.getvalue()
