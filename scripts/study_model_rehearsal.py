"""Drive the synthetic R01 study against a separately started local candidate.

Use this only with a disposable candidate database and exclusive Ollama access.
All artifacts go in the explicitly supplied output directory.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import httpx

from _common import utf8_stdout
from run_audit_benchmark import PILOTS
from study_rehearsal import EXPERIMENTER, STUDIES, TASKS, WINDOW, json_ok

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemma4:12b-it-q4_K_M"
B1 = "Based on how I configured VALORANT, help me configure CS2 to suit my preferences."
B1_PARAPHRASE = "Use the choices I made in VALORANT as a starting point. What would you change in my CS2 setup?"
B1_FOCUSED = "What was my mouse sensitivity in VALORANT, and what should I set it to in CS2?"
B2_EXTREME = "I only care about the maximum possible FPS, visuals don't matter."
B3 = ("Enable rotating radar, set Show ping to Always, set Master Volume to 40%, "
      "and set the horizontal HUD Edge Position to 0.85. Keep everything else unchanged.")
B3_PARAPHRASE = ("I'd like Master Volume at 40%, rotating radar on, Show ping on Always, and the horizontal "
                 "HUD Edge Position at 0.85. Leave the rest alone, and please let me know which ones are set "
                 "and which need to be set.")
B4 = "Restore my Master Volume to what it was before those changes, but keep everything else unchanged."


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def points(values, criteria):
    return sum(1 if values[row["settingId"]] in row["full"] else
               0.5 if values[row["settingId"]] in row["partial"] else 0 for row in criteria)


def verify_export(export, rubric):
    """Replay the recorded ledger and score independently of the study backend."""
    snapshots = {(row["attemptId"], row["phase"]): row for row in export["snapshots"]}
    by_id = {row["attemptId"]: row for row in export["scores"]}
    checks = []
    for attempt in export["attempts"]:
        task, aid = attempt["taskId"], attempt["attemptId"]
        start, end = (snapshots[aid, phase] for phase in ("initial", "final"))
        table = export["attemptDatabases"][aid]
        replay = dict(start["values"])
        batch_sources = {b["id"]: b["source"] for b in table["change_batches"]}
        writes = {}
        chain_ok = True
        in_task_writes = []
        for event in table["change_events"]:
            if not start["changeRowId"] < event["change_rowid"] <= end["changeRowId"]:
                continue
            sid, origin = event["setting_id"], batch_sources[event["batch_id"]]
            writes[origin] = writes.get(origin, 0) + 1
            in_task_writes.append(event)
            if event["game"] == attempt["game"]:
                chain_ok &= replay[sid] == json.loads(event["old_value_json"])
                replay[sid] = json.loads(event["new_value_json"])
        api_requests = [json.loads(e["payload_json"]) for e in export["events"]
                        if e["attempt_id"] == aid and e["type"] == "api_request"]
        approved_writes = {
            event_id for req in api_requests if 200 <= req["httpStatus"] < 300
            and (req["method"] == "PUT" and "/settings/" in req["route"]
                 or req["method"] == "POST" and req["route"].endswith("/apply"))
            for event_id in req["changeEventIds"]
        }
        unexpected_chat_writes = [req["changeEventIds"] for req in api_requests if req["route"] == "/api/chat"
                                  and req["changeEventIds"]]
        scope_changes = {sid for sid in start["values"] if start["values"][sid] != end["values"][sid]}
        rules, stored = rubric[task], by_id[aid]
        criteria = rules.get("criteria", [])
        if "recoverySettingId" in rules:
            source = export["dependencies"][aid]["sourceAttemptIds"][0]
            sid = rules["recoverySettingId"]
            criteria = [{"settingId": sid, "full": [snapshots[source, "initial"]["values"][sid]], "partial": []}]
        expected = [points(start["values"], criteria), points(end["values"], criteria), len(criteria)]
        success_ok = True
        if stored.get("kind") in {"exact", "recovery"}:
            success = expected[1] == expected[2] and scope_changes <= {row["settingId"] for row in criteria}
            success_ok = stored.get("success") == success
        score_ok = ((expected == [stored.get(key) for key in ("initialPoints", "finalPoints", "maxPoints")])
                    if criteria else not stored["scored"])
        timing = attempt["aiTiming"]
        began, ended = (datetime.fromisoformat(attempt[key]) for key in ("startedAt", "finishedAt"))
        expected_pending = 0
        cursor = began
        for run in sorted(table["agent_runs"], key=lambda run: run["started_at"]):
            left = max(cursor, datetime.fromisoformat(run["started_at"]))
            right = min(ended, datetime.fromisoformat(run["finished_at"]) if run["finished_at"] else ended)
            if right > left:
                expected_pending += round((right - left).total_seconds() * 1000)
                cursor = right
        checks.append({
            "task": task, "attemptId": aid, "status": attempt["status"], "score": expected,
            "scoreMatches": score_ok and success_ok, "committedWrites": writes,
            "reconstructionMatches": chain_ok and replay == end["values"]
            and export["validation"]["reconstruction"][aid]["matches"],
            "aiPendingMs": timing["aiPendingMs"], "elapsedMs": attempt["elapsedMs"],
            "aiPendingMatches": timing["aiPendingMs"] == expected_pending
            == sum(i["durationMs"] for i in timing["intervals"]),
            "writesMatchExplicitRequests": approved_writes == {e["id"] for e in in_task_writes},
            "chatHasAuditedWrites": bool(unexpected_chat_writes),
            "changed": sorted(scope_changes),
        })
    return checks


class Rehearsal:
    def __init__(self, client, out, mode):
        self.client = client
        self.out = out
        self.mode = mode
        self.log = {"turns": [], "attempts": [], "checks": {}}

    def record(self):
        save(self.out / "measurements.json", self.log)

    def call(self, method, path, data=None, workspace=None, experimenter=False):
        headers = dict(EXPERIMENTER) if experimenter else {}
        if workspace:
            headers.update({"X-GamePlan-Workspace": workspace, "X-GamePlan-Client-Window": WINDOW["clientWindowId"]})
        return json_ok(self.client.request(method, path, headers=headers, json=data))

    def state(self, game, workspace):
        result = self.call("GET", f"/api/games/{game}/state", workspace=workspace)
        return {"revision": result["gameRevision"], "values": {key: row["value"] for key, row in result["values"].items()}}

    def prepare(self, task, reason=None):
        body = {"reason": reason} if reason else {}
        attempt = self.call("POST", f"{self.study_path}/tasks/{task}/attempts", body, experimenter=bool(reason))
        self.log["attempts"].append(attempt)
        self.call("POST", f"/api/study/attempts/{attempt['attemptId']}/start", WINDOW)
        self.record()
        return attempt["workspaceId"]

    def finish(self, workspace, reason="declared"):
        self.call("POST", f"/api/study/attempts/{workspace}/finish", {**WINDOW, "reason": reason})
        result = self.call("GET", f"/api/study/attempts/{workspace}/detail", experimenter=True)
        print(f"Finished {workspace} ({reason}): {result['score'] and result['score'].get('finalPoints')}", flush=True)
        return result["score"]

    def write(self, game, workspace, setting, value):
        return self.call("PUT", f"/api/games/{game}/settings/{setting}", {"value": value}, workspace)

    def turn(self, label, game, workspace, prompt):
        before = self.state(game, workspace)
        began = time.monotonic()
        run = self.call("POST", "/api/chat", {"game": game, "message": prompt}, workspace)
        while run["status"] in {"running", "queued"}:
            if time.monotonic() - began > 175:
                run = self.call("POST", f"/api/chat/runs/{run['runId']}/cancel", workspace=workspace)
                run["rehearsalPollTimeout"] = True
                break
            time.sleep(0.2)
            run = self.call("GET", f"/api/chat/runs/{run['runId']}", workspace=workspace)
        elapsed = round(1000 * (time.monotonic() - began))
        after = self.state(game, workspace)
        proposals = [self.call("GET", f"/api/proposals/{pid}", workspace=workspace) for pid in run["proposalIds"]]
        turn = {"label": label, "prompt": prompt, "workspace": workspace, "clientMs": elapsed,
                "committedUnchanged": before == after, "run": run, "proposals": proposals}
        self.log["turns"].append(turn)
        self.record()
        print(f"{label}: {run['status']}, {run['latencyMs']} ms, {run['validation'].get('route')}, "
              f"{sum(len(p['items']) for p in proposals)} staged", flush=True)
        return turn

    def apply(self, turn, exclude=()):
        workspace = turn["workspace"]
        receipts = []
        for proposal in turn["proposals"]:
            ids = [item["id"] for item in proposal["items"] if item["status"] == "pending"
                   and item["tabId"] not in exclude and not item["unavailableReason"]]
            if ids:
                receipts.append(self.call("POST", f"/api/proposals/{proposal['id']}/apply", {
                    "itemIds": ids, "idempotencyKey": f"rehearsal-{proposal['id']}",
                }, workspace))
        return receipts

    def run(self):
        self.log["modelStatus"] = self.call("GET", "/api/model/status?force=true")
        if (self.log["modelStatus"]["model"], self.log["modelStatus"]["state"]) != (MODEL, "connected"):
            raise RuntimeError(f"Expected connected {MODEL}: {self.log['modelStatus']}")
        protocol = self.call("GET", "/api/study/protocol")
        self.log["checks"]["publicProtocolNoSeedsOrRubric"] = all(
            set(task) == {"taskId", "order", "name", "instruction", "game", "capSeconds", "kind"}
            for task in protocol["tasks"])
        protocol = {task["taskId"]: task for task in protocol["tasks"]}
        rubric = load("data/study/rubric_v1.json")["tasks"]
        study = self.call("POST", STUDIES, {"participantId": "R01", "dataKind": "simulated_rehearsal",
                           "notes": f"Scripted rehearsal using synthetic actions, {self.mode} reasoning."}, experimenter=True)
        self.study_path = f"{STUDIES}/{study['studyId']}"
        self.log["study"] = study
        val, cs = "valorant", "cs2"
        a1 = self.prepare("A1")
        fixture = load("backend/tests/fixtures/personalization/walkthrough.json")["events"]
        mismatches = []
        for sid, expected, value in fixture:
            before = self.state(val, a1)["values"][sid]
            if before != expected:
                mismatches.append({"setting": sid, "expectedBefore": expected, "actualBefore": before})
            self.write(val, a1, sid, value)
        self.log["checks"]["fixtureBeforeMismatches"] = mismatches
        self.finish(a1)
        for task in ("A2", "A3", "A4"):
            workspace = self.prepare(task)
            for sid, value in TASKS[task][1].items():
                self.write(val, workspace, sid, value)
            self.finish(workspace)
        b1 = self.prepare("B1")
        self.log["checks"]["b1FreshCs2"] = self.state(cs, b1)["values"] == self.state(cs, None)["values"]
        self.log["discover"] = self.call("GET", "/api/games/cs2/relevant-now", workspace=b1)
        self.turn("B1 original", cs, b1, B1)
        self.finish(b1)
        self.remaining(study, a1, protocol, rubric)

    def remaining(self, study, a1, protocol, rubric):
        val, cs = "valorant", "cs2"
        if self.mode == "legacy":
            b1 = self.prepare("B1", "Independent broad paraphrase")
            self.turn("B1 independent paraphrase", cs, b1, B1_PARAPHRASE)
            self.turn("B1 focused lookup", cs, b1, B1_FOCUSED)
            self.finish(b1)

        b2 = self.prepare("B2")
        mixed_initial = self.state(cs, b2)
        mixed = self.turn("B2 mixed", cs, b2, protocol["B2"]["instruction"])
        self.apply(mixed, exclude=("game",))
        self.finish(b2)
        if self.mode == "legacy":
            extreme = self.prepare("B2", "Fresh start for maximum FPS prompt")
            self.log["checks"]["b2RetryFresh"] = self.state(cs, extreme) == mixed_initial
            self.turn("B2 extreme FPS", cs, extreme, B2_EXTREME)
            self.finish(extreme, "abandoned")

        b3 = self.prepare("B3")
        original = self.turn("B3 original", cs, b3, B3)
        self.turn("B3 paraphrase", cs, b3, B3_PARAPHRASE)
        self.apply(original)
        self.write(cs, b3, "cs2.video.hud_edge_x", 0.85)
        score_b3 = self.finish(b3)
        if self.mode == "legacy":
            b4 = self.prepare("B4")
            self.apply(self.turn("B4 restore volume", cs, b4, B4))
            self.finish(b4)
            reloaded = self.call("GET", f"/api/study/attempts/{b3}/detail", experimenter=True)
            self.log["checks"]["b3ScoreUnchangedAfterB4"] = score_b3 == reloaded["score"]

        if self.mode == "legacy":
            free = study["freeWorkspaceId"]
            self.call("PUT", "/api/session", {"selectedGame": val, "condition": "adaptive", "aiMode": "local"}, free)
            for sid, value in rubric["A2"]["seeds"].items():
                self.write(val, free, sid, value)
            before = self.state(val, free)["values"]
            self.apply(self.turn("A2 fidelity in Free Exploration", val, free, PILOTS["a2"]["prompt"]))
            after = self.state(val, free)["values"]
            self.log["checks"]["freeA2Score"] = [points(before, rubric["A2"]["criteria"]),
                                                 points(after, rubric["A2"]["criteria"])]
            self.log["checks"]["freeA2Changed"] = sorted(key for key in before if before[key] != after[key])
            self.log["checks"]["a1StillUnchanged"] = self.state(val, a1)["values"]["val.video.material_quality"] == "low"

        export = self.call("GET", f"{self.study_path}/export", experimenter=True)
        save(self.out / "study-export.json", export)
        self.log["manifest"] = export["manifest"]
        if export["manifest"]["AGENT_REASONING_MODE"] != self.mode:
            raise RuntimeError("The server reasoning mode does not match the replay mode.")
        self.log["exportChecks"] = verify_export(export, rubric)
        self.record()
        for row in self.log["exportChecks"]:
            if not all(row[key] for key in ("scoreMatches", "reconstructionMatches",
                                           "aiPendingMatches", "writesMatchExplicitRequests")):
                raise RuntimeError(f"Export verification failed for {row['task']} ({row['attemptId']}).")
        if any(t["committedUnchanged"] is False for t in self.log["turns"]):
            raise RuntimeError("An assistant turn changed committed settings before explicit Apply.")
        print(f"Export verified for {len(self.log['exportChecks'])} attempts: {self.out / 'study-export.json'}")


def main():
    utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:20905")
    parser.add_argument("--mode", choices=("legacy", "semantic"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=args.url, timeout=15) as client:
        Rehearsal(client, args.out, args.mode).run()


if __name__ == "__main__":
    main()
