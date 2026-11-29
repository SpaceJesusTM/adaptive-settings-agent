"""Research export, committed-state replay, and derived AI timing."""
from __future__ import annotations

import csv
import io
import re
from contextlib import closing
from datetime import datetime

from ..domain.db import loads
from ..domain.scenarios import ALL_TABLES
from ..domain.values import values_equal
from .repository import stamp, unpack_snapshot, unpack_unavailability
from .workspaces import Workspace

CSV_FIELDS = {
    "attempts": ("dataKind", "attemptId", "studyId", "taskId", "game", "condition", "status", "createdAt", "startedAt",
                 "deadlineAt", "finishedAt", "finishReason", "restartReason", "createdBy", "elapsedMs",
                 "dependencyStatus", "sourceAttemptIds", "sourceStatus", "aiPendingMs", "aiPendingWithoutParticipantEventsMs"),
    "events": ("dataKind", "seq", "event_id", "ts_utc", "study_id", "task_id", "attempt_id", "workspace_id", "client_window_id",
               "game", "condition", "actor", "source", "type", "correlation_id", "setting_id", "before_json",
               "after_json", "payload_json", "client_ts", "client_event_id"),
    "scores": ("dataKind", "attemptId", "studyId", "taskId", "rubricVersion", "kind", "status", "scored", "reason",
               "unavailabilityId", "maxPoints",
               "initialPoints", "finalPoints", "initialPercent", "finalPercent", "pointGain", "initialFullCount",
               "initialPartialCount", "fullCount",
               "partialCount", "success", "sourceStatus", "experimenterAssisted", "method", "methodActor", "criteria", "finalChanges", "protectedSettingViolations",
               "processViolations", "unintendedFinalChanges"),
    "proposalLedger": ("dataKind", "studyId", "attemptId", "taskId", "workspaceId", "game", "condition", "proposalId", "itemId",
                       "runId", "proposalSource", "discoverCardId", "settingId", "position", "disposition", "itemStatus",
                       "statusReason", "proposedValue", "editedValue", "committedValue", "editedButUnchanged", "editCount",
                       "deselectedAtApply", "appliedBatchId", "changeEventId", "lateAfterFinish", "proposalCreatedAt"),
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


PROPOSAL_ITEM_ROUTE = re.compile(r"^/api/proposals/([^/]+)/items/([^/]+)$")
PROPOSAL_APPLY_ROUTE = re.compile(r"^/api/proposals/([^/]+)/apply$")


def _proposal_activity(events):
    """Per-item edit counts and, per proposal, the item sets the participant chose in each successful apply."""
    edits, applies = {}, {}
    for event in events:
        if event["source"] not in {"api", "client_auto"} or event["type"] != "api_request":
            continue
        payload = loads(event["payload_json"], {})
        if payload.get("httpStatus") != 200:
            continue
        route = payload.get("route", "")
        if payload.get("method") == "PATCH" and (m := PROPOSAL_ITEM_ROUTE.match(route)):
            edits[m.group(2)] = edits.get(m.group(2), 0) + 1
        elif payload.get("method") == "POST" and (m := PROPOSAL_APPLY_ROUTE.match(route)):
            chosen = (payload.get("body") or {}).get("itemIds")
            if isinstance(chosen, list):
                applies.setdefault(m.group(1), []).append(set(chosen))
    return edits, applies


def proposal_ledger(base, tables, events):
    """Normalized disposition of every proposal item.

    Precedence: late_after_finish, applied (accepted_unchanged or edited_then_accepted, by comparing the committed value
    with the originally proposed one), explicit reject, deselected (left out of a successful apply), else unresolved_at_finish.
    An edit back to the proposed value is accepted_unchanged with editedButUnchanged.
    """
    edits, applies = _proposal_activity(events)
    proposals = {p["id"]: p for p in tables["proposals"]}
    batches = {}
    for batch in tables["change_batches"]:
        if batch["proposal_id"]:
            batches.setdefault(batch["proposal_id"], set()).add(batch["id"])
    commits = {}
    for event in sorted(tables["change_events"], key=lambda e: e["change_rowid"]):
        commits[event["batch_id"], event["setting_id"]] = event
    rows = []
    for item in sorted(tables["proposal_items"], key=lambda i: (i["proposal_id"], i["position"])):
        proposal = proposals.get(item["proposal_id"])
        if proposal is None:
            continue
        proposed = loads(item["proposed_value_json"])
        edited = loads(item["edited_value_json"]) if item["edited_value_json"] is not None else None
        commit = None
        if item["status"] == "applied":
            found = [commits[b, item["setting_id"]] for b in batches.get(proposal["id"], ())
                     if (b, item["setting_id"]) in commits]
            commit = max(found, key=lambda e: e["change_rowid"]) if found else None
        committed = loads(commit["new_value_json"]) if commit else (edited if edited is not None else proposed)
        deselected = item["status"] != "applied" and any(item["id"] not in chosen for chosen in applies.get(proposal["id"], ()))
        if proposal["late_after_finish"]:
            disposition = "late_after_finish"
        elif item["status"] == "applied":
            disposition = "accepted_unchanged" if values_equal(committed, proposed) else "edited_then_accepted"
        elif item["status"] == "rejected":
            disposition = "rejected"
        elif deselected:
            disposition = "deselected"
        else:
            disposition = "unresolved_at_finish"
        count = edits.get(item["id"], 0)
        card = (loads(proposal["plan_json"], {}) or {}).get("discoverCard") or {}
        rows.append({
            **base, "proposalId": proposal["id"], "itemId": item["id"], "runId": proposal["run_id"],
            "proposalSource": proposal["source"], "discoverCardId": card.get("cardId"), "settingId": item["setting_id"],
            "position": item["position"], "disposition": disposition, "itemStatus": item["status"],
            "statusReason": item["status_reason"], "proposedValue": proposed, "editedValue": edited,
            "committedValue": committed if item["status"] == "applied" else None,
            "editedButUnchanged": bool(count and edited is None and item["status"] == "applied"
                                       and values_equal(committed, proposed)),
            "editCount": count, "deselectedAtApply": deselected,
            "appliedBatchId": commit["batch_id"] if commit else None, "changeEventId": commit["id"] if commit else None,
            "lateAfterFinish": bool(proposal["late_after_finish"]), "proposalCreatedAt": proposal["created_at"],
        })
    return rows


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

    attempt_views, dependencies, databases, validation, ledger = [], {}, {}, {}, []
    proposal_cursors = {
        event["attempt_id"]: loads(event["payload_json"]).get("proposalRowIdAtFinish")
        for event in events if event["source"] == "lifecycle" and event["type"] == "attempt_finished"
    }
    by_attempt = {}
    for snapshot in snapshots:
        by_attempt.setdefault(snapshot["attemptId"], {})[snapshot["phase"]] = snapshot
    manifest = loads(study["manifest_json"])
    time_caps_enforced = manifest.setdefault("timeCapsEnforced", True)
    manifest.setdefault("timeCapsMode", "enforced" if time_caps_enforced else "disabled")
    for attempt in attempts:
        workspace = Workspace.from_attempt(attempt)
        attempt_id = workspace.id
        tables = _workspace_tables(manager, workspace, attempt["finished_at"], proposal_cursors.get(attempt_id))
        databases[attempt_id] = tables
        ledger.extend(proposal_ledger(
            {"dataKind": study["data_kind"], "studyId": study_id, "attemptId": attempt_id, "taskId": attempt["task_id"],
             "workspaceId": attempt_id, "game": attempt["game"], "condition": attempt["condition"]},
            tables, [e for e in events if e["attempt_id"] == attempt_id]))
        dependencies[attempt_id] = loads(attempt["dependency_json"])
        view = manager.attempt_view(attempt, experimenter=True, time_caps_enforced=time_caps_enforced)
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

    current = manager.manifest()
    manifest.update(format="gameplan-study", exportVersion="v1", exportedAt=at, dataKind=study["data_kind"],
                    gitCommitAtExport=current["gitCommit"], buildSourceAtExport=current["buildSource"],
                    definitionHashesAtExport=current["definitionHashes"])
    free_workspace = Workspace(study_id)
    free_path = manager.root / study_id / "study-free.db"
    free_tables = _workspace_tables(manager, free_workspace, None) if free_path.is_file() else None
    if free_tables:
        # Free Exploration has no finish, so a pending item is "unresolved" as of the export.
        ledger.extend(proposal_ledger(
            {"dataKind": study["data_kind"], "studyId": study_id, "attemptId": None, "taskId": None,
             "workspaceId": free_workspace.id, "game": None, "condition": None},
            free_tables, [e for e in events if e["workspace_id"] == free_workspace.id]))
    return {
        "manifest": manifest, "protocol": manager.protocol,
        "study": {"studyId": study_id, "participantId": study["participant_id"],
                  "protocolVersion": study["protocol_version"], "createdAt": study["created_at"],
                  "dataKind": study["data_kind"], "freeWorkspaceId": free_workspace.id},
        "attempts": attempt_views, "dependencies": dependencies, "snapshots": snapshots, "scores": scores,
        "unavailableTasks": unavailability,
        "events": events, "attemptDatabases": databases, "notes": notes, "assessments": assessments,
        "freeWorkspaceDatabase": free_tables, "proposalLedger": ledger,
        "validation": {"reconstruction": validation},
    }


def export_csv(export, table):
    from ..domain.db import dumps

    kind = export["study"]["dataKind"]
    rows = [{**row, "dataKind": kind} for row in export[table]]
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
