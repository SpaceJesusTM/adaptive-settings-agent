#!/usr/bin/env python3
"""Read-only verifier for a GamePlan v1 export and its retained workspace DBs.

Run: python3 scripts/verify_study_export.py EXPORT DB_ROOT --source SNAPSHOT_ROOT
JSON is written to stdout. Exit 1 means an integrity comparison failed, even
if the task outcome itself was successful. Missing observations are null.
"""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3


MANUAL = {"manual", "manual_batch", "preset"}
RECOVERY = MANUAL | {"ai_applied", "fallback_applied", "rule_applied", "history_applied", "undo"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def database(path, tables):
    # The rehearsal DBs are closed archival copies. Immutable mode prevents
    # SQLite from creating WAL/SHM files alongside the read-only evidence.
    if Path(str(path) + "-wal").exists():
        raise ValueError(f"Expected a closed, checkpointed database: {path}")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = {}
        for table in tables:
            columns = {
                "change_events": "rowid AS change_rowid, *",
                "proposals": "rowid AS proposal_rowid, *",
            }.get(table, "*")
            rows[table] = [dict(row) for row in db.execute(f'SELECT {columns} FROM "{table}" ORDER BY rowid')]
        return rows


def catalog(root, game):
    prefix = {"valorant": "val", "cs2": "cs2"}[game]
    raw = read_json(root / "data" / "catalogs" / f"{game}.json")
    defaults, protected = {}, set()
    for tab in raw["tabs"]:
        for subtab in tab["subtabs"]:
            for section in subtab["sections"]:
                for setting in section["settings"]:
                    if setting["control"] == "preset":
                        continue
                    sid = f"{prefix}.{tab['id']}.{setting['key']}"
                    defaults[sid] = setting["sample"]
                    if (tab["id"] in {"audio", "controls", "crosshair", "kbmouse"}
                            or setting["key"] in {"resolution", "aspect_ratio", "aspect_ratio_method",
                                                  "team_color_crosshair"}
                            or (tab["id"] == "general" and section.get("id") == "mouse")):
                        protected.add(sid)
    return defaults, protected


def diff(before, after):
    return [{"settingId": key, "before": before.get(key), "after": after.get(key)}
            for key in sorted(before.keys() | after.keys())
            if key not in before or key not in after or before[key] != after[key]]


def replay(initial, final, changes, game):
    values = initial["values"].copy()
    issues = []
    for event in changes:
        if event["game"] != game:
            continue
        sid = event["setting_id"]
        old = json.loads(event["old_value_json"])
        if sid not in values or values[sid] != old:
            issues.append({"eventId": event["id"], "settingId": sid,
                           "replayedBefore": values.get(sid), "expectedBefore": old})
        values[sid] = json.loads(event["new_value_json"])
    differences = [{"settingId": row["settingId"], "replayed": row["before"], "final": row["after"]}
                   for row in diff(values, final["values"])]
    return values, {"matches": not differences and not issues, "differences": differences,
                    "eventChainIssues": issues}


def score(task, rules, initial, final, changes, protected, actor_by_change, batches, target):
    kind = task["kind"]
    if kind == "personal":
        return {"kind": kind, "scored": False}
    if kind == "recovery" and target is None:
        return {"kind": kind, "scored": False, "reason": "volume_history_unavailable"}
    criteria = rules.get("criteria")
    if kind == "recovery":
        criteria = [{"settingId": rules["recoverySettingId"], "full": [target], "partial": []}]
    results = []
    for criterion in criteria:
        sid = criterion["settingId"]
        before, after = initial[sid], final[sid]
        points = {value: 1 for value in criterion["full"]}
        points.update({value: 0.5 for value in criterion["partial"]})
        results.append({"settingId": sid, "before": before, "after": after,
                        "initialPoints": points.get(before, 0), "finalPoints": points.get(after, 0)})
    initial_points = [row["initialPoints"] for row in results]
    final_points = [row["finalPoints"] for row in results]
    maximum = len(results)
    changed = diff(initial, final)
    result = {
        "kind": kind, "scored": True, "criteria": results, "maxPoints": maximum, "finalChanges": changed,
        "initialPoints": sum(initial_points), "finalPoints": sum(final_points),
        "initialPercent": 100 * sum(initial_points) / maximum,
        "finalPercent": 100 * sum(final_points) / maximum,
        "pointGain": sum(final_points) - sum(initial_points),
        "initialFullCount": initial_points.count(1), "initialPartialCount": initial_points.count(0.5),
        "fullCount": final_points.count(1), "partialCount": final_points.count(0.5),
    }
    if kind == "goal":
        result["protectedSettingViolations"] = [row for row in changed if row["settingId"] in protected]
        result["processViolations"] = [
            {"settingId": e["setting_id"], "eventId": e["id"], "batchId": e["batch_id"],
             "actor": actor_by_change.get(e["id"]), "source": batches[e["batch_id"]]["source"],
             "before": json.loads(e["old_value_json"]), "after": json.loads(e["new_value_json"]),
             "restoredByFinish": initial[e["setting_id"]] == final[e["setting_id"]]}
            for e in changes if e["setting_id"] in protected
        ]
    else:
        targets = {row["settingId"] for row in results}
        result["unintendedFinalChanges"] = [row for row in changed if row["settingId"] not in targets]
        result["nonTargetCommits"] = [e["id"] for e in changes if e["setting_id"] not in targets]
        result["success"] = sum(final_points) == maximum and not result["unintendedFinalChanges"]
        if kind == "recovery":
            sources = [batches[e["batch_id"]]["source"] for e in changes if e["setting_id"] in targets]
            result["method"] = sources[-1] if sources else None
    return result


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def participant_time(event, start, end):
    receipt = timestamp(event["ts_utc"])
    if event["source"] == "ui" and event["client_ts"]:
        try:
            client = timestamp(event["client_ts"])
            if start <= client <= end and client <= receipt:
                return client
        except (TypeError, ValueError):
            pass
    return receipt


def ai_timing(runs, events, start, end):
    intervals = []
    for run in runs:
        lo = max(timestamp(run["started_at"]), start)
        hi = min(timestamp(run["finished_at"]) if run["finished_at"] else end, end)
        if lo < hi:
            intervals.append((lo, hi))
    union = []
    for lo, hi in sorted(intervals):
        if union and lo <= union[-1][1]:
            union[-1] = (union[-1][0], max(hi, union[-1][1]))
        else:
            union.append((lo, hi))
    times = [participant_time(e, start, end) for e in events
             if e["actor"] == "participant" and e["source"] in {"api", "ui"}]
    details = [{"startedAt": lo.isoformat(timespec="milliseconds"),
                "finishedAt": hi.isoformat(timespec="milliseconds"),
                "durationMs": (hi - lo) // timedelta(milliseconds=1),
                "participantEventCount": sum(lo < moment < hi for moment in times)}
               for lo, hi in union]
    return {"derived": True, "intervals": details,
            "aiPendingMs": sum(i["durationMs"] for i in details),
            "aiPendingWithoutParticipantEventsMs": sum(i["durationMs"] for i in details
                                                        if not i["participantEventCount"])}


def proposals(db, changes, api):
    by_batch_setting = {(e["batch_id"], e["setting_id"]): e for e in changes}
    batch_proposals = {b["id"]: b["proposal_id"] for b in db["change_batches"]}
    edits = defaultdict(list)
    applies = {}
    for event, request in api:
        route = request["route"].split("/")
        if len(route) == 6 and route[2] == "proposals" and route[4] == "items":
            edits[route[5]].append({"seq": event["seq"], "value": request["body"].get("value"),
                                    "httpStatus": request["httpStatus"]})
        if len(route) == 5 and route[2] == "proposals" and route[4] == "apply" and request["httpStatus"] == 200:
            candidates = [*request.get("changeBatchIds", []), request["response"].get("batchId")]
            # The response body can be omitted for a large proposal. Batch links survive in the audit receipt.
            batch = next((bid for bid in candidates if batch_proposals.get(bid) == route[3]), None)
            if batch:
                for item in request["body"].get("itemIds") or []:
                    applies[item] = batch
    output = []
    for proposal in db["proposals"]:
        items = []
        for item in db["proposal_items"]:
            if item["proposal_id"] != proposal["id"]:
                continue
            sid, item_id = item["setting_id"], item["id"]
            batch_id = applies.get(item_id, proposal["applied_batch_id"])
            commit = by_batch_setting.get((batch_id, sid)) if item["status"] == "applied" else None
            original = json.loads(item["proposed_value_json"])
            applied = json.loads(commit["new_value_json"]) if commit else None
            items.append({"itemId": item_id, "settingId": sid, "status": item["status"],
                          "statusReason": item["status_reason"], "baseline": json.loads(item["baseline_value_json"]),
                          "original": original, "applied": applied, "editRequests": edits[item_id],
                          "storedEdit": json.loads(item["edited_value_json"] or "null"),
                          "appliedEventId": commit["id"] if commit else None,
                          "appliedValueDiffersFromOriginal": applied != original if commit else None,
                          "why": item["why"], "tradeoff": item["tradeoff"], "basedOn": item["based_on"]})
        output.append({"proposalId": proposal["id"], "runId": proposal["run_id"],
                       "source": proposal["source"], "status": proposal["status"], "items": items})
    return output


def evidence_for_task(task, dep, source_results, snapshots, databases, db, initial):
    attempt_ids = dep.get("sourceAttemptIds", [])
    copied = dep.get("copiedEvents", [])
    expected_rule = task["dependency"]
    problems = []
    target, carried = None, {}
    local_rows = {e["id"]: e for e in db["change_events"] if e["change_rowid"] <= initial["changeRowId"]}
    source_ids = set()
    if dep.get("status") == "resolved":
        source_id, = attempt_ids
        source = source_results[source_id]
        source_final = snapshots[source_id]["final"]
        rule = expected_rule["rule"]
        if (source["taskId"] != expected_rule["taskId"] or source["status"] != "completed"
                or timestamp(source["finish"]) > timestamp(initial["capturedAt"]) or dep.get("rule") != rule
                or dep.get("requiredTaskId") != expected_rule["taskId"]
                or dep.get("sourceSnapshotIds") != [source_final["snapshotId"]]):
            problems.append("Incorrect prerequisite task, rule or snapshot")
        carried = source["replayedFinal"]
        source_rows = {e["id"]: e for e in source["committedChanges"]}
        source_batches = {b["id"]: b for b in databases[source_id]["change_batches"]}
        batches = {b["id"]: b for b in db["change_batches"]}
        if rule == "cross_game_manual":
            source_ids = {eid for eid, event in source_rows.items()
                          if source_batches[event["batch_id"]]["source"] in MANUAL
                          and source["changeActors"].get(eid) == "participant"}
        elif rule == "volume_history":
            sid = task["recoverySettingId"]
            target = snapshots[source_id]["initial"]["values"][sid]
            source_ids = {eid for eid, event in source_rows.items() if event["setting_id"] == sid
                          and source_batches[event["batch_id"]]["source"] in RECOVERY}
            if target != dep.get("recoveryTarget") or not source_ids:
                problems.append("Recovery target or copied history disagrees with exact-task evidence")
        for mapping in copied:
            old = source_rows.get(mapping["sourceEventId"])
            new = local_rows.get(mapping["eventId"])
            columns = ("game", "setting_id", "old_value_json", "new_value_json", "revision_after", "created_at")
            if (not old or not new or old["batch_id"] != mapping["sourceBatchId"]
                    or new["batch_id"] != mapping["batchId"]
                    or any(old[key] != new[key] for key in columns)
                    or source_batches[old["batch_id"]]["source"] != batches[new["batch_id"]]["source"]):
                problems.append(f"Copied event does not match its original: {mapping}")
    elif expected_rule and (dep.get("status"), dep.get("reason")) != ("overridden", "experimenter_selected_default"):
        problems.append("No resolved dependency or documented default override")
    elif not expected_rule and attempt_ids:
        problems.append("Independent task cites a source attempt")
    if (len(copied) != len(source_ids) or {m["sourceEventId"] for m in copied} != source_ids
            or {m["eventId"] for m in copied} != local_rows.keys()):
        problems.append("Copied source or local event set differs from protocol")
    return target, carried, problems


def verify(export, db_root, root):
    protocol = read_json(root / "data/study/protocol_v1.json")
    rubric = read_json(root / "data/study/rubric_v1.json")
    definitions = {t["taskId"]: t for t in protocol["tasks"]}
    snapshots = defaultdict(dict)
    for snap in export["snapshots"]:
        snapshots[snap["attemptId"]][snap["phase"]] = snap
    grouped = defaultdict(list)
    for event in export["events"]:
        grouped[event["attempt_id"]].append(event)

    study_id = export["study"]["studyId"]
    directory = db_root / "studies" / study_id
    if not directory.is_dir():
        directory = db_root
    study_path = directory.parent / "study.db"
    study = database(study_path, ["studies", "attempts", "snapshots", "scores", "study_events", "notes", "assessments"]) if study_path.exists() else None
    disk_attempts = {r["attempt_id"]: r for r in study["attempts"]} if study else {}
    disk_scores = {r["attempt_id"]: json.loads(r["score_json"]) for r in study["scores"]} if study else {}
    disk_snapshots = {r["snapshot_id"]: r for r in study["snapshots"]} if study else {}
    platform_scores = {s["attemptId"]: s for s in export["scores"]}
    problems = []
    manifest = export["manifest"]
    caps_enforced = manifest.get("timeCapsEnforced", True)
    mode = "enforced" if caps_enforced else "disabled"
    if not isinstance(caps_enforced, bool) or manifest.get("timeCapsMode", mode) != mode:
        problems.append("Invalid time caps mode in the export manifest")
    if export["protocol"] != protocol or manifest["rubricVersion"] != rubric["version"]:
        problems.append("Protocol definition or rubric version mismatch")
    if study:
        stored = next((json.loads(row["manifest_json"]) for row in study["studies"] if row["study_id"] == study_id), None)
        if stored is None or stored.get("timeCapsEnforced", True) != caps_enforced:
            problems.append("Exported time caps mode differs from study.db")
        study_events = [event for event in study["study_events"] if event["study_id"] == study_id]
        if export["events"] != study_events:
            problems.append("Exported study event rows differ from study.db")
    free_export = export["freeWorkspaceDatabase"]
    free_db = database(directory / "study-free.db", free_export) if free_export is not None else {}
    problems.extend(f"Free Exploration DB and export differ in {table}"
                    for table in differing_tables(free_export or {}, free_db))
    ids = {a["attemptId"] for a in export["attempts"]}
    if any(e["study_id"] != study_id or (e["attempt_id"] and e["attempt_id"] not in ids)
           for e in export["events"]):
        problems.append("Study or attempt event join failed")
    catalogs = {game: catalog(root, game) for game in {t["game"] for t in definitions.values()}}
    results, databases = {}, {}
    for attempt in export["attempts"]:
        aid, tid, game = (attempt[key] for key in ("attemptId", "taskId", "game"))
        task = definitions[tid]
        rules = rubric["tasks"][tid]
        events = grouped[aid]
        dep = export["dependencies"][aid]
        exported_db = export["attemptDatabases"][aid]
        db = database(directory / f"{aid}.db", exported_db)
        databases[aid] = db
        errors = []
        errors.extend(f"Attempt DB and export differ in {table}"
                      for table in differing_tables(exported_db, db))
        if study:
            row = disk_attempts[aid]
            fields = {"study_id": "studyId", "task_id": "taskId", "game": "game", "condition": "condition",
                      "status": "status", "started_at": "startedAt", "deadline_at": "deadlineAt",
                      "finished_at": "finishedAt", "finish_reason": "finishReason", "created_by": "createdBy",
                      "restart_reason": "restartReason", "created_at": "createdAt"}
            if any(row[k] != attempt[v] for k, v in fields.items()) or json.loads(row["dependency_json"]) != dep:
                errors.append("Attempt or dependency metadata differs from study.db")
        initial = snapshots[aid]["initial"]
        final = snapshots[aid].get("final")
        if final is None or attempt["startedAt"] is None:
            problems.append(f"{aid}: verifier requires a started attempt with a final snapshot")
            continue
        for snap in (initial, final):
            if study:
                row = disk_snapshots.get(snap["snapshotId"])
                if (not row or row["attempt_id"] != aid or row["phase"] != snap["phase"]
                        or row["captured_at"] != snap["capturedAt"] or row["change_rowid"] != snap["changeRowId"]
                        or json.loads(row["values_json"]) != snap["values"]
                        or json.loads(row["pending_drafts_json"]) != snap["pendingDrafts"]):
                    errors.append(f"Snapshot differs from study.db: {snap['snapshotId']}")
        if (attempt["game"], attempt["condition"], attempt["studyId"]) != (task["game"], task["condition"], study_id):
            errors.append("Attempt context disagrees with protocol")
        if any((e["task_id"], e["workspace_id"], e["game"], e["condition"])
               != (tid, attempt["workspaceId"], game, attempt["condition"]) for e in events):
            errors.append("Event context disagrees with attempt")
        target, carried, copy_errors = evidence_for_task(
            {**task, **rules}, dep, results, snapshots, databases, db, initial)
        errors.extend(copy_errors)
        scenario = read_json(root / "data/scenarios" / f"{task['scenario']}.json")
        expected = {**catalogs[game][0], **scenario.get("values", {}).get(game, {})}
        if dep.get("status") == "resolved" and task["dependency"]["rule"] != "cross_game_manual":
            expected.update(carried)
        expected.update(rules.get("seeds", {}))
        init_diff = diff(expected, initial["values"])
        if init_diff:
            errors.append("Initial fixture differs from protocol")
        current = defaultdict(dict)
        for row in db["setting_values"]:
            current[row["game"]][row["setting_id"]] = json.loads(row["value_json"])
        for other in catalogs.keys() - {game}:
            base = {**catalogs[other][0], **scenario.get("values", {}).get(other, {})}
            expected_other = carried if dep.get("rule") == "cross_game_manual" and carried else base
            if diff(expected_other, current[other]):
                errors.append(f"Unexpected source/other-game settings in {other}")
        if task["dependency"] and task["dependency"]["rule"] == "cross_game_manual":
            copied_ids = {m["eventId"]: m["batchId"] for m in dep["copiedEvents"]}
            for run in db["agent_runs"]:
                outcome = json.loads(run["result_json"] or "{}")
                sources = [o.get("source") or {} for o in outcome.get("crossGameOpportunities", [])]
                compared = [s for c in outcome.get("crossGameComparisons", [])
                            for s in c.get("valorantSettings", [])]
                if any(s["settingId"] not in carried or s["currentValue"] != carried[s["settingId"]]
                       for s in compared):
                    errors.append(f"Cross-game comparison disagrees with A1 values in {run['id']}")
                for source in sources:
                    if source.get("game") == "valorant" and source.get("sourceKind") == "user_manual":
                        if (copied_ids.get(source.get("eventId")) != source.get("batchId")
                                or not source.get("batchId")
                                or carried.get(source["settingId"]) != source["value"]):
                            errors.append(f"Unlinked cross-game evidence in {run['id']}")
        start, end = map(timestamp, (attempt["startedAt"], attempt["finishedAt"]))
        deadline_at = attempt["deadlineAt"]
        elapsed = (end - start) // timedelta(milliseconds=1)
        if caps_enforced:
            deadline = timestamp(deadline_at) if deadline_at is not None else None
            valid_cap = deadline is not None and deadline - start == timedelta(seconds=task["capSeconds"]) and end <= deadline
        else:
            valid_cap = deadline_at is None and attempt["status"] != "timed_out" and attempt["finishReason"] != "cap"
        if elapsed != attempt["elapsedMs"] or end < start or not valid_cap:
            errors.append("Elapsed time, cap or finish is inconsistent")
        starts = [e for e in events if e["type"] == "attempt_started"]
        finishes = [e for e in events if e["type"] == "attempt_finished"]
        if (len(starts) != 1 or timestamp(starts[0]["ts_utc"]) != start or len(finishes) != 1
                or any(json.loads(finishes[0]["payload_json"]).get(k) != v for k, v in {
                    "finalSnapshotId": final["snapshotId"], "finishedAt": attempt["finishedAt"],
                    "reason": attempt["finishReason"], "status": attempt["status"]}.items())):
            errors.append("Lifecycle events disagree with attempt or frozen snapshot")
        finish_record = json.loads(finishes[0]["payload_json"]) if finishes else {}
        proposal_cursor = finish_record.get("proposalRowIdAtFinish")
        late_proposals = {p["id"] for p in db["proposals"]
                          if timestamp(p["created_at"]) > end
                          or (proposal_cursor is not None and p["proposal_rowid"] > proposal_cursor)}
        if late_proposals != {p["id"] for p in exported_db["proposals"] if p["late_after_finish"]}:
            errors.append("Late proposal flags differ from the freeze boundary")
        window = [e for e in db["change_events"] if initial["changeRowId"] < e["change_rowid"] <= final["changeRowId"]]
        changes = sorted(window, key=lambda e: e["change_rowid"])
        values, validation = replay(initial, final, changes, game)
        if not validation["matches"] or validation != export["validation"]["reconstruction"][aid]:
            errors.append("Replay failed or differs from platform validation")
        if diff(values, current[game]):
            errors.append("Frozen result differs from retained attempt DB values")
        api = [(e, json.loads(e["payload_json"])) for e in events if e["source"] == "api"]
        joins = defaultdict(list)
        for event, request in api:
            for eid in request["changeEventIds"]:
                joins[eid].append(event)
        actors = {eid: rows[0]["actor"] for eid, rows in joins.items() if len(rows) == 1}
        if any(len(joins[e["id"]]) != 1 for e in changes):
            errors.append("Commit lacks a unique audited actor/action")
        batches = {b["id"]: b for b in db["change_batches"]}
        batch_count = Counter()
        change_count = Counter()
        seen_batches = set()
        reversals = []
        seen_values = defaultdict(list)
        for e in changes:
            eid, bid, sid = e["id"], e["batch_id"], e["setting_id"]
            key = f"{actors.get(eid, 'unknown')}:{batches[bid]['source']}"
            change_count[key] += 1
            if bid not in seen_batches:
                seen_batches.add(bid)
                batch_count[key] += 1
            prior = seen_values[sid] or [initial["values"].get(sid)]
            new = json.loads(e["new_value_json"])
            if new in prior:
                reversals.append(eid)
            seen_values[sid] = prior + [new]
        actual_score = score(task, rules, initial["values"], values, changes, catalogs[game][1], actors, batches, target)
        official = platform_scores[aid]
        # Compare only the fields this verifier computes; the platform may add attribution
        # annotations (e.g. changedBy, experimenterAssisted) that do not affect the score.
        score_diffs = {k: {"independent": v, "platform": official.get(k)}
                       for k, v in actual_score.items()
                       if k != "nonTargetCommits" and project_onto(official.get(k), v) != v}
        export_score_body = {k: v for k, v in official.items()
                             if k not in {"attemptId", "studyId", "taskId", "rubricVersion", "status"}}
        if score_diffs or (study and disk_scores.get(aid) != export_score_body):
            errors.append("Independent, exported or stored scores differ")
        timing = ai_timing(db["agent_runs"], events, start, end)
        if timing != attempt["aiTiming"]:
            errors.append("AI timing differs from platform calculation")
        late = [e["seq"] for e in events if e["type"] != "attempt_finished" and timestamp(e["ts_utc"]) > end]
        late_ledger = [e["id"] for e in db["change_events"] if e["change_rowid"] > final["changeRowId"]]
        if late_ledger:
            errors.append("Commits after the frozen ledger cursor")
        pending_items = {item["id"] for draft in final["pendingDrafts"] for item in draft["items"]}
        retained_pending = {i["id"] for p in db["proposals"] if p["status"] == "pending"
                            and p["id"] not in late_proposals for i in db["proposal_items"]
                            if i["proposal_id"] == p["id"] and i["status"] == "pending"}
        if pending_items != retained_pending:
            errors.append("Pending item IDs differ between frozen snapshot and retained DB")
        runs = [{"runId": r["id"], "status": r["status"], "latencyMs": r["latency_ms"], "error": r["error"],
                 "result": json.loads(r["result_json"] or "null"), "trace": json.loads(r["validation_json"] or "null"),
                 "tools": json.loads(r["tool_calls_json"] or "[]")} for r in db["agent_runs"]]
        protected_values = {sid: values[sid] for sid in sorted(catalogs[game][1])} if task["kind"] == "goal" else {}
        ui = [e for e in events if e["source"] == "ui" and start <= participant_time(e, start, end) <= end]
        dispositions = proposals(db, changes, api)
        if any(i["status"] == "applied" and not i["appliedEventId"]
               for p in dispositions for i in p["items"]):
            errors.append("Applied proposal item has no linked commit")
        results[aid] = {
            "taskId": tid, "condition": attempt["condition"], "start": attempt["startedAt"],
            "finish": attempt["finishedAt"], "deadline": attempt["deadlineAt"], "capSeconds": task["capSeconds"],
            "status": attempt["status"], "finishReason": attempt["finishReason"], "elapsedMs": elapsed,
            "initialSnapshotId": initial["snapshotId"], "finalSnapshotId": final["snapshotId"],
            "initialDifferences": init_diff, "initialValues": initial["values"], "replayedFinal": values,
            "finalProtectedValues": protected_values, "dependency": dep, "independentRecoveryTarget": target,
            "reconstruction": validation, "score": actual_score, "scoreDifferences": score_diffs,
            "committedChanges": changes, "changeActors": actors,
            "commitBatchCounts": dict(batch_count), "changedSettingCounts": dict(change_count),
            "correctionOrReversalEventIds": reversals, "uiCounts": dict(Counter(e["type"] for e in ui)),
            "apiSeqByRoute": route_sequences(api), "postFinishReceipts": late, "postFinishLedger": late_ledger,
            "lateProposalIds": sorted(late_proposals),
            "discoverEvents": [e for e in ui if e["type"].startswith("discover_")],
            "interventions": [e for e in events if e["source"] == "note" or e["type"] == "intervention"],
            "aiTiming": timing, "observedAiOnlyWaitMs": None, "chatMessages": db["chat_messages"], "aiRuns": runs,
            "proposals": dispositions, "pendingAtFinish": final["pendingDrafts"], "errors": errors,
        }
        problems.extend(f"{aid}: {error}" for error in errors)
    events = export["events"]
    duplicates = {key: [v for v, n in Counter(e[key] for e in events if e[key]).items() if n > 1]
                  for key in ("event_id", "client_event_id", "seq")}
    inversions = [[a["seq"], b["seq"]] for a, b in zip(events, events[1:])
                  if timestamp(a["ts_utc"]) > timestamp(b["ts_utc"])]
    clients = [e for e in events if e["client_ts"]]
    client_inversions = [[a["seq"], b["seq"]] for a, b in zip(clients, clients[1:])
                         if timestamp(a["client_ts"]) > timestamp(b["client_ts"])]
    sequences = {e["seq"] for e in events}
    gaps = sorted(set(range(min(sequences), max(sequences) + 1)) - sequences) if sequences else []
    if any(duplicates.values()) or inversions:
        problems.append("Duplicate event identifiers or server timestamp inversions")
    return {"studyId": study_id, "participantId": export["study"]["participantId"],
            "manifest": export["manifest"], "studyDbCompared": bool(study),
            "attempts": results, "eventCount": len(events), "duplicateIds": duplicates, "sequenceGaps": gaps,
            "serverTimestampInversions": inversions, "clientTimestampInversions": client_inversions,
            "elapsedMs": sum(r["elapsedMs"] for r in results.values()),
            "aiPendingMs": sum(r["aiTiming"]["aiPendingMs"] for r in results.values()),
            "freeExperimenterEvents": [e for e in grouped[None] if e["actor"] == "experimenter"],
            "studyNotes": export["notes"],
            "assessments": export["assessments"], "errors": problems}


def project_onto(value, reference):
    """Restrict `value` to the keys present in `reference`, recursively through lists and dicts."""
    if isinstance(reference, dict) and isinstance(value, dict):
        return {k: project_onto(value.get(k), v) for k, v in reference.items()}
    if isinstance(reference, list) and isinstance(value, list) and len(reference) == len(value):
        return [project_onto(v, r) for v, r in zip(value, reference)]
    return value


def differing_tables(exported, disk):
    for table, rows in exported.items():
        comparable = [{k: v for k, v in row.items() if k != "late_after_finish"} for row in rows]
        key = lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False)
        if sorted(disk[table], key=key) != sorted(comparable, key=key):
            yield table


def route_sequences(api):
    routes = defaultdict(list)
    for event, request in api:
        routes[f"{request['method']} {request['route']}"].append(event["seq"])
    return dict(routes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("db_root", type=Path, help="db root or directory containing the attempt DBs")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1],
                        help="source tree containing the matching v1 protocol, rubric, scenarios and catalogues")
    args = parser.parse_args()
    try:
        result = verify(read_json(args.export), args.db_root, args.source)
    except (KeyError, OSError, TypeError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Verification could not complete: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
