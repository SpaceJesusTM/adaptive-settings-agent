"""Workspace resolution, lifecycle and dependency selection."""
from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import RLock

from ..domain.db import dumps, loads, new_id, write_tx
from ..domain.errors import Conflict, DomainError, Invalid, NotFound
from ..domain.scenarios import load_scenario
from ..domain.store import DEFAULT_HARDWARE
from ..domain.values import values_equal
from ..services import Services, build_services
from . import repository
from .fixtures import (MANUAL_SOURCES, RECOVERY_SOURCES, capture_final, changes_between, initialize,
                       load_definitions)
from .repository import StudyRepository, record_event, stamp, unpack_snapshot, unpack_unavailability
from .scoring import score_attempt

WORKSPACE_HEADER = "X-GamePlan-Workspace"
ACTOR_HEADER = "X-GamePlan-Actor"
WINDOW_HEADER = "X-GamePlan-Client-Window"
INITIATOR_HEADER = "X-GamePlan-Initiator"
OPEN = {"prepared", "in_progress"}
# A timed-out attempt's committed final state is a valid source (labelled `sourceStatus`); an abandoned one only by override.
SOURCE_STATUSES = ("completed", "timed_out")
OVERRIDE_STATUSES = SOURCE_STATUSES + ("abandoned",)
EXPIRY_TICK_S = 1.0
PUBLIC_TASK_FIELDS = ("taskId", "order", "name", "instruction", "game", "capSeconds", "kind")


class ExperimenterRequired(DomainError):
    status_code = 403
    code = "experimenter_required"


def actor_for(request):
    return "experimenter" if request.headers.get(ACTOR_HEADER) == "experimenter" else "participant"


def is_auto(request):
    """True for requests the client made on its own (polling, follow-up refreshes), with no participant gesture."""
    return request.headers.get(INITIATOR_HEADER, "").lower() == "auto"


def require_experimenter(request):
    if actor_for(request) != "experimenter":
        raise ExperimenterRequired("This endpoint is available in experimenter mode.")


@dataclass(frozen=True)
class Workspace:
    study_id: str
    attempt_id: str | None = None
    task_id: str | None = None
    game: str | None = None
    condition: str | None = None

    @property
    def id(self):
        return self.attempt_id or f"free:{self.study_id}"

    @classmethod
    def from_attempt(cls, row):
        return cls(row["study_id"], row["attempt_id"], row["task_id"], row["game"], row["condition"])


class WorkspaceManager:
    def __init__(self, default: Services):
        self.default = default
        self.root = default.settings.db_path.parent / "studies"
        self.repo = StudyRepository(self.root / "study.db")
        self.protocol, self.rubric = load_definitions(default.settings.project_root, default.registry)
        self.tasks = {task["taskId"]: task for task in self.protocol["tasks"]}
        self._cache: dict[str, Services] = {}
        self._cache_lock = RLock()
        self._locks: dict[str, asyncio.Lock] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self.rearm_expiry()

    def lock(self, workspace):
        return self._locks.setdefault(workspace.study_id, asyncio.Lock())

    def study(self, study_id):
        row = self.repo.row("SELECT * FROM studies WHERE study_id = ?", (study_id,))
        if row is None:
            raise NotFound("Unknown study")
        return row

    def attempt(self, attempt_id):
        row = self.repo.row("SELECT * FROM attempts WHERE attempt_id = ?", (attempt_id,))
        if row is None:
            raise NotFound("Unknown attempt")
        return row

    def workspace(self, workspace_id):
        if workspace_id.startswith("free:"):
            study_id = workspace_id.removeprefix("free:")
            self.study(study_id)
            return Workspace(study_id)
        return Workspace.from_attempt(self.attempt(workspace_id))

    def services(self, workspace=None, *, initialize_db=False):
        if workspace is None:
            return self.default
        with self._cache_lock:
            if workspace.id in self._cache:
                return self._cache[workspace.id]
            name = f"{workspace.attempt_id}.db" if workspace.attempt_id else "study-free.db"
            db_path = self.root / workspace.study_id / name
            if workspace.attempt_id and not initialize_db and not db_path.is_file():
                raise Conflict("The attempt database is missing.", code="workspace_database_missing")
            default = self.default
            settings = replace(default.settings, db_path=db_path, backup_dir=db_path.parent / "backups")
            services = build_services(settings, registry=default.registry, model_factory=default.runner.model_factory,
                                      seed=workspace.attempt_id is None)
            if workspace.attempt_id:
                self._guard_late_proposals(workspace, services)
            if not initialize_db:
                self._cache[workspace.id] = services
            return services

    def _guard_late_proposals(self, workspace, services):
        """Refuse AI proposal persistence once the attempt is past its deadline or no longer in progress."""
        stage = services.proposals.auto_stage_for_run

        def guarded(conn, game, *, run_id, **kwargs):
            attempt = self.attempt(workspace.id)
            deadline = attempt["deadline_at"]
            if attempt["status"] == "in_progress" and (deadline is None or stamp() < deadline):
                return stage(conn, game, run_id=run_id, **kwargs)
            event_type = "ai_proposal_blocked_after_deadline" if deadline else "ai_proposal_blocked_after_finish"
            with self.repo.connect(write=True) as study_conn:
                record_event(study_conn, workspace, event_type=event_type, actor="system",
                             source="lifecycle", correlation_id=run_id, payload={"runId": run_id, "status": attempt["status"]})
            return {"proposalId": None, "stagedCount": 0, "alreadyPendingCount": 0, "idempotentReplay": False}

        services.proposals.auto_stage_for_run = guarded

    def rearm_expiry(self):
        """Finalize in-progress attempts at their deadline even when no request arrives (also after a restart)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        for attempt in self.repo.rows("SELECT attempt_id, deadline_at FROM attempts WHERE status = 'in_progress'"):
            self._arm(attempt["attempt_id"], attempt["deadline_at"])

    def _arm(self, attempt_id, deadline_at):
        if deadline_at is None:
            return
        loop = asyncio.get_running_loop()
        remaining = (datetime.fromisoformat(deadline_at) - repository.clock()).total_seconds()
        # Re-evaluated every tick against the wall-clock deadline, so a suspended process or a clock change cannot defer expiry.
        delay = min(max(remaining, 0.0) + 0.05, EXPIRY_TICK_S)
        previous = self._timers.pop(attempt_id, None)
        if previous:
            previous.cancel()
        self._timers[attempt_id] = loop.call_later(
            delay, lambda: asyncio.ensure_future(self._expire_at_deadline(attempt_id)))

    async def _expire_at_deadline(self, attempt_id):
        self._timers.pop(attempt_id, None)
        try:
            attempt = self.attempt(attempt_id)
            if attempt["status"] != "in_progress":
                return
            workspace = Workspace.from_attempt(attempt)
            async with self.lock(workspace):
                attempt = await self.expire(workspace)
        except DomainError:
            return
        if attempt["status"] == "in_progress":
            self._arm(attempt_id, attempt["deadline_at"])

    def task(self, task_id):
        if task_id not in self.tasks:
            raise NotFound("Unknown task")
        return self.tasks[task_id]

    def public_protocol(self):
        return {"version": self.protocol["version"], "tasks": [
            {key: task[key] for key in PUBLIC_TASK_FIELDS} for task in self.tasks.values()
        ]}

    def build_identity(self):
        """The build commit and where it came from: git, then GAMEPLAN_BUILD_ID, then BUILD_INFO, else unknown."""
        root = self.default.settings.project_root
        try:
            commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                                    capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            commit = ""
        if commit:
            return commit, "git"
        if env := os.environ.get("GAMEPLAN_BUILD_ID", "").strip():
            return env[:200], "env:GAMEPLAN_BUILD_ID"
        try:
            info = (root / "BUILD_INFO").read_text(encoding="utf-8").strip()
        except OSError:
            info = ""
        if info:
            return info.splitlines()[0][:200], "file:BUILD_INFO"
        return "unknown", "unknown"

    def manifest(self):
        settings = self.default.settings
        commit, build_source = self.build_identity()
        scenarios = {task["scenario"] for task in self.tasks.values()}
        study_dir = settings.project_root / "data" / "study"
        hashes = {name: hashlib.sha256((study_dir / name).read_bytes()).hexdigest()
                  for name in ("protocol_v1.json", "rubric_v1.json")}
        return {"protocolVersion": self.protocol["version"], "rubricVersion": self.rubric["version"],
                "gitCommit": commit, "buildSource": build_source, "definitionHashes": hashes, "modelTag": settings.ollama_model or None,
                "AGENT_REASONING_MODE": settings.agent_reasoning_mode,
                "AGENT_DISCOVERY_POLICY": settings.agent_discovery_policy,
                "storeChatHistory": settings.store_chat_history,
                "timeCapsEnforced": settings.study_time_caps_enforced,
                "timeCapsMode": "enforced" if settings.study_time_caps_enforced else "disabled",
                "scenarios": {s: {"simulatedHardware": {**DEFAULT_HARDWARE, **load_scenario(settings.scenario_dir, s).get("hardware", {})}}
                              for s in sorted(scenarios)}}

    def create_study(self, participant_id, notes, data_kind="participant"):
        if data_kind not in repository.DATA_KINDS:
            raise Invalid("Unknown data kind.")
        study_id = new_id("study")
        at = stamp()
        manifest = {**self.manifest(), "dataKind": data_kind}
        workspace = Workspace(study_id)
        with self.repo.connect(write=True) as conn:
            conn.execute("INSERT INTO studies(study_id, participant_id, protocol_version, created_at, manifest_json, data_kind) "
                         "VALUES (?,?,?,?,?,?)",
                         (study_id, participant_id, self.protocol["version"], at, dumps(manifest), data_kind))
            record_event(conn, workspace, event_type="study_created", actor="experimenter", source="lifecycle", ts=at)
        if notes:
            self.add_note(study_id, None, None, "note", notes)
        return self.study_view(study_id, experimenter=True)

    async def expire_study(self, study_id):
        for attempt in self.repo.rows(
            "SELECT * FROM attempts WHERE study_id = ? AND status = 'in_progress' AND deadline_at <= ? ORDER BY rowid",
            (study_id, stamp()),
        ):
            await self.expire(Workspace.from_attempt(attempt))

    def study_view(self, study_id, *, experimenter=False):
        study = self.study(study_id)
        time_caps_enforced = loads(study["manifest_json"]).get("timeCapsEnforced", True)
        view = dict(studyId=study_id, participantId=study["participant_id"], protocolVersion=study["protocol_version"],
                    createdAt=study["created_at"], dataKind=study["data_kind"], timeCapsEnforced=time_caps_enforced,
                    freeWorkspaceId=f"free:{study_id}", tasks=[])
        attempts = self.repo.rows("SELECT * FROM attempts WHERE study_id = ? ORDER BY rowid", (study_id,))
        unavailable_tasks = {row["task_id"] for row in self.repo.rows(
            "SELECT task_id FROM task_unavailability WHERE study_id = ? AND cleared_at IS NULL", (study_id,)
        )}
        for task in self.tasks.values():
            matching = [a for a in attempts if a["task_id"] == task["taskId"]]
            views = [self.attempt_view(a, experimenter=experimenter, time_caps_enforced=time_caps_enforced)
                     for a in matching]
            status = matching[-1]["status"] if matching else "not_started"
            if task["taskId"] in unavailable_tasks:
                status = "unavailable"
            view["tasks"].append(dict(taskId=task["taskId"], order=task["order"], name=task["name"],
                                      status=status, attempts=views,
                                      currentAttemptId=matching[-1]["attempt_id"] if matching else None))
        return view

    def attempt_view(self, attempt, *, experimenter=False, dependency=False, time_caps_enforced=None):
        if time_caps_enforced is None:
            study = self.study(attempt["study_id"])
            time_caps_enforced = loads(study["manifest_json"]).get("timeCapsEnforced", True)
        view = dict(attemptId=attempt["attempt_id"], studyId=attempt["study_id"], taskId=attempt["task_id"],
                    workspaceId=attempt["attempt_id"], game=attempt["game"], status=attempt["status"],
                    startedAt=attempt["started_at"], deadlineAt=attempt["deadline_at"], finishedAt=attempt["finished_at"],
                    serverNow=stamp(), finishReason=attempt["finish_reason"], timeCapsEnforced=time_caps_enforced)
        if experimenter:
            view["condition"] = attempt["condition"]
        if dependency:
            raw = loads(attempt["dependency_json"])
            view["dependency"] = {key: raw[key] for key in ("status", "sourceAttemptIds")}
        return view

    def _dependency(self, study_id, task, rules, override):
        rule = task["dependency"]
        dependency = {"status": "not_required", "sourceAttemptIds": [], "sourceSnapshotIds": [],
                      "copiedEvents": []}
        if rule is None:
            if override:
                raise Invalid("This task has no prerequisite to override.")
            return dependency, {}, []
        prereq = rule["taskId"]
        dependency.update(rule=rule["rule"], requiredTaskId=prereq)
        where = "SELECT * FROM attempts WHERE study_id = ? AND task_id = ? AND status IN (%s)"
        if override and override != "default":
            statuses = OVERRIDE_STATUSES
            source = self.repo.row((where % ",".join("?" * len(statuses))) + " AND attempt_id = ?",
                                   (study_id, prereq, *statuses, override))
        else:
            statuses = SOURCE_STATUSES
            source = self.repo.row((where % ",".join("?" * len(statuses))) + " ORDER BY rowid DESC LIMIT 1",
                                   (study_id, prereq, *statuses))
        source_id = source["attempt_id"] if source else None
        snapshots = self.repo.snapshots(source_id) if source else {}
        final = snapshots.get("final")
        initial = snapshots.get("initial")
        if override == "default":
            dependency.update(status="overridden", reason="experimenter_selected_default")
            return dependency, {}, []
        events = []
        if initial and final and rule["rule"] != "values":
            with closing(self.services(Workspace.from_attempt(source)).store.connect()) as conn:
                events = changes_between(conn, initial["changeRowId"], final["changeRowId"])
            events = [e for e in events if e["game"] == source["game"]]
        if not initial or not final:
            reason = "completed_prerequisite_unavailable"
        elif rule["rule"] == "volume_history":
            sid = rules["recoverySettingId"]
            events = [e for e in events if e["setting_id"] == sid and e["source"] in RECOVERY_SOURCES]
            # A net-zero change (final == initial) leaves nothing to recover, so it is never a free success.
            unchanged = values_equal(initial["values"][sid], final["values"][sid])
            reason = None if events and not unchanged else "volume_change_unavailable"
            if not reason:
                dependency["recoveryTarget"] = initial["values"][sid]
        else:
            reason = None
        if reason:
            raise Conflict("The prerequisite evidence is unavailable.", code="dependency_missing",
                           details={"status": "dependency_missing", "reason": reason})
        dependency.update(status="resolved", sourceAttemptIds=[source_id], sourceSnapshotIds=[final["snapshotId"]],
                          sourceStatus=source["status"])
        if override:
            dependency["override"] = "experimenter_selected_attempt"
        if rule["rule"] == "cross_game_manual":
            actors = self.change_actors(source_id)
            events = [e for e in events if e["source"] in MANUAL_SOURCES and actors.get(e["id"]) == "participant"]
        return dependency, {source["game"]: final["values"]}, events

    def change_actors(self, attempt_id):
        return {
            event_id: row["actor"]
            for row in self.repo.rows(
                "SELECT actor, payload_json FROM study_events WHERE attempt_id = ? AND source IN ('api', 'client_auto') ORDER BY seq",
                (attempt_id,),
            )
            for event_id in loads(row["payload_json"]).get("changeEventIds", [])
        }

    def _latest_attempt(self, study_id, task_id):
        return self.repo.row(
            "SELECT * FROM attempts WHERE study_id = ? AND task_id = ? ORDER BY rowid DESC LIMIT 1", (study_id, task_id)
        )

    def _active_unavailability(self, study_id, task_id):
        return self.repo.row(
            "SELECT * FROM task_unavailability WHERE study_id = ? AND task_id = ? AND cleared_at IS NULL",
            (study_id, task_id),
        )

    async def mark_unavailable(self, study_id, task_id, reason):
        task = self.task(task_id)
        previous = self._active_unavailability(study_id, task_id)
        if previous:
            return unpack_unavailability(previous)
        current = self._latest_attempt(study_id, task_id)
        if current and current["status"] in {"completed", "timed_out"}:
            raise Conflict("This task already has a finished outcome.", code="task_already_finished")
        workspace = (Workspace.from_attempt(current) if current else
                     Workspace(study_id, task_id=task_id, game=task["game"], condition=task["condition"]))
        if current and current["status"] in OPEN:
            current = await self.finish(workspace, "experimenter_stop", "experimenter", None)
            if current["status"] == "timed_out":
                raise Conflict("This task already has a finished outcome.", code="task_already_finished")
        marker = new_id("unavailable")
        with self.repo.connect(write=True) as conn:
            row = conn.execute(
                "INSERT INTO task_unavailability(unavailability_id, study_id, task_id, prior_attempt_id, recorded_at, reason) "
                "VALUES (?,?,?,?,?,?) RETURNING *",
                (marker, study_id, task_id, workspace.attempt_id, stamp(), reason),
            ).fetchone()
            record_event(conn, workspace, event_type="intervention", actor="experimenter", source="lifecycle",
                         ts=row["recorded_at"], correlation_id=marker,
                         payload={"kind": "task_unavailable", "reason": reason})
        return unpack_unavailability(row)

    async def prepare(self, study_id, task_id, *, reason, override, actor):
        task = self.task(task_id)
        rules = self.rubric["tasks"][task_id]
        if override and actor != "experimenter":
            raise ExperimenterRequired("Selecting a prerequisite override requires experimenter mode.")
        unavailable = self._active_unavailability(study_id, task_id)
        if unavailable and (actor != "experimenter" or not reason):
            raise Conflict("This task is unavailable right now. Ask the experimenter for help.",
                           code="task_unavailable")
        current = self._latest_attempt(study_id, task_id)
        if current and not reason:
            if override:
                raise Invalid("An override on an existing task attempt requires a restart reason.")
            return current
        if current and actor != "experimenter":
            raise ExperimenterRequired("Restarting a task requires experimenter mode.")
        if (current and current["status"] == "prepared" and current["restart_reason"] == reason
                and loads(current["dependency_json"]).get("requestedOverride") == override):
            return current

        try:
            dependency, carried, history = self._dependency(study_id, task, rules, override)
        except Conflict as exc:
            if exc.code != "dependency_missing":
                raise
            workspace = Workspace(study_id, task_id=task_id, game=task["game"], condition=task["condition"])
            with self.repo.connect(write=True) as conn:
                record_event(conn, workspace, event_type="dependency_missing", actor=actor, source="lifecycle",
                             payload=exc.details)
            if actor == "participant":
                raise Conflict("This task is unavailable right now. Ask the experimenter for help.",
                               code=exc.code, details={"status": "dependency_missing"}) from exc
            raise
        if override:
            dependency["requestedOverride"] = override
        workspace = Workspace(study_id, new_id("attempt"), task_id, task["game"], task["condition"])
        services = self.services(workspace, initialize_db=True)
        at = stamp()
        inspection_source = None
        if dependency.get("rule") == "cross_game_manual" and dependency["status"] == "resolved":
            source = self.attempt(dependency["sourceAttemptIds"][0])
            inspection_source = (self.repo, source)
        values, cursor, copied = initialize(
            services, task, rules, carried, history, at, inspection_source=inspection_source,
        )
        dependency["copiedEvents"] = copied
        if current and current["status"] in OPEN:
            await self.finish(Workspace.from_attempt(current), "abandoned", "experimenter", None)
        with self.repo.connect(write=True) as conn:
            conn.execute(
                "INSERT INTO attempts(attempt_id, study_id, task_id, game, condition, status, created_at, restart_reason, "
                "created_by, dependency_json) VALUES (?,?,?,?,?,'prepared',?,?,?,?)",
                (workspace.id, study_id, task_id, task["game"], task["condition"], at, reason, actor, dumps(dependency)),
            )
            snapshot_id = new_id("snap")
            conn.execute("INSERT INTO snapshots VALUES (?,?,'initial',?,?,?,'[]')",
                         (snapshot_id, workspace.id, at, dumps(values), cursor))
            if unavailable:
                marker = unavailable["unavailability_id"]
                conn.execute("UPDATE task_unavailability SET cleared_at=? WHERE unavailability_id=?", (at, marker))
                record_event(conn, workspace, event_type="intervention", actor=actor, source="lifecycle", ts=at,
                             correlation_id=marker, payload={"kind": "task_reopened", "reason": reason})
            record_event(conn, workspace, event_type="attempt_prepared", actor=actor, source="lifecycle", ts=at,
                         payload={"restartReason": reason, "replacesAttemptId": current["attempt_id"] if current else None})
            record_event(conn, workspace, event_type="fixture_initialized", actor="system", source="study_fixture", ts=at,
                         payload={"initialSnapshotId": snapshot_id, "dependency": dependency,
                                  "seededSettingIds": list(rules.get("seeds", {})), "scenario": task["scenario"]})
            if override:
                record_event(conn, workspace, event_type="dependency_override", actor=actor, source="lifecycle",
                             payload={"reason": reason, "override": override})
        with self._cache_lock:
            self._cache[workspace.id] = services
        return self.attempt(workspace.id)

    async def expire(self, workspace):
        if workspace.attempt_id is None:
            return None
        attempt = self.attempt(workspace.id)
        deadline = attempt["deadline_at"]
        if attempt["status"] == "in_progress" and deadline is not None and stamp() >= deadline:
            return await self.finish(workspace, "cap", "system", None)
        return attempt

    async def start(self, workspace, actor, client_window_id):
        attempt = await self.expire(workspace)
        if attempt["status"] != "prepared":
            return attempt
        now = repository.clock()
        started = stamp(now)
        study = self.study(workspace.study_id)
        # The persisted deadline carries the study's timing mode into every in-progress attempt.
        deadline = None
        if loads(study["manifest_json"]).get("timeCapsEnforced", True):
            deadline = stamp(now + timedelta(seconds=self.task(workspace.task_id)["capSeconds"]))
        with self.repo.connect(write=True) as conn:
            conn.execute("UPDATE attempts SET status='in_progress', started_at=?, deadline_at=? WHERE attempt_id=?",
                         (started, deadline, workspace.id))
            record_event(conn, workspace, event_type="attempt_started", actor=actor, source="lifecycle", ts=started,
                         client_window_id=client_window_id, payload={"deadlineAt": deadline})
        self._arm(workspace.id, deadline)
        return self.attempt(workspace.id)

    async def finish(self, workspace, reason, actor, client_window_id):
        attempt = self.attempt(workspace.id)
        if attempt["status"] not in OPEN:
            return attempt
        now = stamp()
        if attempt["deadline_at"] is not None and now >= attempt["deadline_at"]:
            status, reason, at = "timed_out", "cap", attempt["deadline_at"]
        elif reason == "cap":
            raise Conflict("The attempt deadline has not elapsed.", code="attempt_cap_not_elapsed")
        elif reason in {"abandoned", "experimenter_stop"}:
            status, at = "abandoned", now
        elif attempt["status"] != "in_progress":
            raise Conflict("Start the attempt before finishing it.", code="attempt_not_active")
        else:
            status, at = "completed", now

        services = self.services(workspace)
        values, cursor, proposal_cursor, drafts = capture_final(services.store, workspace.game, at)
        initial = self.repo.snapshots(workspace.id)["initial"]
        with closing(services.store.connect()) as conn:
            changes = changes_between(conn, initial["changeRowId"], cursor)
            runs = conn.execute("SELECT id FROM agent_runs WHERE status = 'running' ORDER BY rowid").fetchall()
        actors = self.change_actors(workspace.id)
        interventions = self.repo.row("SELECT COUNT(*) FROM study_events WHERE attempt_id = ? AND type = 'intervention' "
                                      "AND source = 'note'", (workspace.id,))[0]
        score = score_attempt(
            self.task(workspace.task_id), self.rubric["tasks"][workspace.task_id], initial["values"], values,
            [{**event, "actor": actors.get(event["id"])} for event in changes if event["game"] == workspace.game],
            services.registry, loads(attempt["dependency_json"]), interventions=interventions,
        )
        final_id = new_id("snap")
        timer = self._timers.pop(workspace.id, None)
        if timer:
            timer.cancel()
        with self.repo.connect(write=True) as conn:
            conn.execute("UPDATE attempts SET status=?, finished_at=?, finish_reason=? WHERE attempt_id=?",
                         (status, at, reason, workspace.id))
            conn.execute("INSERT INTO snapshots VALUES (?,?,'final',?,?,?,?)",
                         (final_id, workspace.id, at, dumps(values), cursor, dumps(drafts)))
            conn.execute("INSERT INTO scores VALUES (?,?,?)", (workspace.id, self.rubric["version"], dumps(score)))
            record_event(conn, workspace, event_type="attempt_finished", actor=actor, source="lifecycle",
                         client_window_id=client_window_id,
                         payload={"status": status, "reason": reason, "finishedAt": at, "finalSnapshotId": final_id,
                                  "proposalRowIdAtFinish": proposal_cursor})

        for run in runs:
            run_id = run["id"]
            outcome = await services.runner.cancel(run_id)
            if outcome["status"] == "running":
                # A server restart or a task cancelled before its coroutine first ran can leave a DB row running.
                with closing(services.store.connect()) as conn, write_tx(conn):
                    conn.execute("UPDATE agent_runs SET status='cancelled', finished_at=?, error=? "
                                 "WHERE id=? AND status='running'", (stamp(), "Cancelled at task end", run_id))
                outcome = services.runner.status(run_id)
            with self.repo.connect(write=True) as conn:
                record_event(conn, workspace, event_type="ai_run_cancelled_at_task_end", actor="system",
                             source="lifecycle", correlation_id=run_id,
                             payload={"runId": run_id, "status": outcome["status"], "late": status == "timed_out"})
        return self.attempt(workspace.id)

    def detail(self, workspace):
        row = self.repo.row("SELECT * FROM scores WHERE attempt_id = ?", (workspace.id,))
        snapshots = self.repo.snapshots(workspace.id)
        event_count = self.repo.row("SELECT COUNT(*) FROM study_events WHERE attempt_id = ?", (workspace.id,))[0]
        return {"initialSnapshot": snapshots.get("initial"), "finalSnapshot": snapshots.get("final"),
                "score": loads(row["score_json"]) if row else None, "eventsCount": event_count,
                "dependency": loads(self.attempt(workspace.id)["dependency_json"])}

    def _record_workspace(self, study_id, task_id, attempt_id):
        self.study(study_id)
        if task_id:
            self.task(task_id)
        if attempt_id:
            workspace = self.workspace(attempt_id)
            if workspace.study_id != study_id or workspace.attempt_id is None or (
                task_id and workspace.task_id != task_id
            ):
                raise Invalid("The attempt must belong to the specified study and task.")
            return workspace
        return Workspace(study_id, task_id=task_id)

    def add_note(self, study_id, task_id, attempt_id, kind, text, probe=None):
        workspace = self._record_workspace(study_id, task_id, attempt_id)
        probe = probe or {}
        if kind == "navigation_probe":
            if not probe.get("target") or not probe.get("startTs") or not probe.get("endTs"):
                raise Invalid("A navigation probe needs a target and start and end times.")
            try:
                start, end = (datetime.fromisoformat(probe[key]) for key in ("startTs", "endTs"))
                if end < start or (start.tzinfo is None) != (end.tzinfo is None):
                    raise ValueError
            except ValueError:
                raise Invalid("Navigation probe times must be ISO timestamps with the end after the start.") from None
        elif probe:
            raise Invalid("Only a navigation probe takes a target or times.")
        note = dict(noteId=new_id("note"), studyId=study_id, taskId=workspace.task_id, attemptId=attempt_id,
                    createdAt=stamp(), kind=kind, text=text)
        with self.repo.connect(write=True) as conn:
            conn.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", tuple(note.values()))
            record_event(conn, workspace, event_type=kind, actor="experimenter", source="note",
                         correlation_id=note["noteId"], payload=probe or None)
        return {**note, **probe}

    def add_assessment(self, study_id, task_id, attempt_id, instrument, responses, actor):
        workspace = self._record_workspace(study_id, task_id, attempt_id)
        assessment = dict(assessmentId=new_id("assessment"), studyId=study_id, taskId=workspace.task_id,
                          attemptId=attempt_id, createdAt=stamp(), actor=actor, instrument=instrument,
                          responses=responses)
        with self.repo.connect(write=True) as conn:
            conn.execute("INSERT INTO assessments VALUES (?,?,?,?,?,?,?,?)",
                         (*tuple(assessment.values())[:-1], dumps(responses)))
            record_event(conn, workspace, event_type="assessment_recorded", actor=actor, source="assessment",
                         correlation_id=assessment["assessmentId"], payload={"instrument": instrument})
        return assessment
