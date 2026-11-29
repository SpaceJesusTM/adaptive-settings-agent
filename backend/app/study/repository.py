"""Study metadata and audit trail, independent of simulator workspace tables."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone

from ..domain.db import connect, dumps, loads, new_id, write_tx

SCHEMA = """
CREATE TABLE IF NOT EXISTS studies (
    study_id TEXT PRIMARY KEY,
    participant_id TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    data_kind TEXT NOT NULL DEFAULT 'participant'
        CHECK (data_kind IN ('participant','simulated_rehearsal','developer'))
);
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id TEXT PRIMARY KEY,
    study_id TEXT NOT NULL REFERENCES studies(study_id),
    task_id TEXT NOT NULL,
    game TEXT NOT NULL,
    condition TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('prepared','in_progress','completed','timed_out','abandoned')),
    created_at TEXT NOT NULL,
    started_at TEXT,
    deadline_at TEXT,
    finished_at TEXT,
    finish_reason TEXT,
    restart_reason TEXT,
    created_by TEXT NOT NULL,
    dependency_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_by_study_task ON attempts(study_id, task_id);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_attempt_per_task ON attempts(study_id, task_id)
    WHERE status IN ('prepared','in_progress');
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id TEXT PRIMARY KEY,
    attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),
    phase TEXT NOT NULL CHECK (phase IN ('initial','final')),
    captured_at TEXT NOT NULL,
    values_json TEXT NOT NULL,
    change_rowid INTEGER NOT NULL,
    pending_drafts_json TEXT NOT NULL,
    UNIQUE (attempt_id, phase)
);
CREATE TABLE IF NOT EXISTS scores (
    attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
    rubric_version TEXT NOT NULL,
    score_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS study_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    ts_utc TEXT NOT NULL,
    study_id TEXT NOT NULL REFERENCES studies(study_id),
    task_id TEXT,
    attempt_id TEXT REFERENCES attempts(attempt_id),
    workspace_id TEXT NOT NULL,
    client_window_id TEXT,
    game TEXT,
    condition TEXT,
    actor TEXT NOT NULL,
    source TEXT NOT NULL,
    type TEXT NOT NULL,
    correlation_id TEXT,
    setting_id TEXT,
    before_json TEXT,
    after_json TEXT,
    payload_json TEXT NOT NULL,
    client_ts TEXT,
    client_event_id TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS events_by_study ON study_events(study_id, seq);
CREATE INDEX IF NOT EXISTS events_by_attempt ON study_events(attempt_id, seq);
CREATE TABLE IF NOT EXISTS notes (
    note_id TEXT PRIMARY KEY,
    study_id TEXT NOT NULL REFERENCES studies(study_id),
    task_id TEXT,
    attempt_id TEXT REFERENCES attempts(attempt_id),
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessments (
    assessment_id TEXT PRIMARY KEY,
    study_id TEXT NOT NULL REFERENCES studies(study_id),
    task_id TEXT,
    attempt_id TEXT REFERENCES attempts(attempt_id),
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    instrument TEXT NOT NULL,
    responses_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_unavailability (
    unavailability_id TEXT PRIMARY KEY,
    study_id TEXT NOT NULL REFERENCES studies(study_id),
    task_id TEXT NOT NULL,
    prior_attempt_id TEXT REFERENCES attempts(attempt_id),
    recorded_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    cleared_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_unavailability_per_task
    ON task_unavailability(study_id, task_id) WHERE cleared_at IS NULL;
PRAGMA user_version = 2;
"""


DATA_KINDS = ("participant", "simulated_rehearsal", "developer")


def clock() -> datetime:
    return datetime.now(timezone.utc)


def stamp(value: datetime | None = None) -> str:
    return (value or clock()).isoformat(timespec="milliseconds")


def record_event(conn, workspace, *, event_type, actor, source, ts=None, client_window_id=None,
                 correlation_id=None, setting_id=None, before=None, after=None, payload=None,
                 client_ts=None, client_event_id=None):
    cur = conn.execute(
        "INSERT INTO study_events(event_id, ts_utc, study_id, task_id, attempt_id, workspace_id, "
        "client_window_id, game, condition, actor, source, type, correlation_id, setting_id, "
        "before_json, after_json, payload_json, client_ts, client_event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(client_event_id) DO NOTHING",
        (new_id("sev"), ts or stamp(), workspace.study_id, workspace.task_id, workspace.attempt_id, workspace.id,
         client_window_id, workspace.game, workspace.condition, actor, source, event_type, correlation_id,
         setting_id, dumps(before) if before is not None else None, dumps(after) if after is not None else None,
         dumps(payload or {}), client_ts, client_event_id),
    )
    return cur.rowcount == 1


def unpack_snapshot(row):
    return dict(snapshotId=row["snapshot_id"], attemptId=row["attempt_id"], phase=row["phase"],
                capturedAt=row["captured_at"], values=loads(row["values_json"]),
                changeRowId=row["change_rowid"], pendingDrafts=loads(row["pending_drafts_json"]))


def unpack_unavailability(row):
    return dict(studyId=row["study_id"], taskId=row["task_id"], status="unavailable",
                unavailabilityId=row["unavailability_id"], recordedAt=row["recorded_at"],
                reason=row["reason"], priorAttemptId=row["prior_attempt_id"])


class StudyRepository:
    def __init__(self, path):
        self.path = path
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            # Studies created before `dataKind` existed read as participant data; the experimenter can tell from the notes.
            if "data_kind" not in {r["name"] for r in conn.execute("PRAGMA table_info(studies)")}:
                conn.execute("ALTER TABLE studies ADD COLUMN data_kind TEXT NOT NULL DEFAULT 'participant'")

    @contextmanager
    def connect(self, *, write=False):
        with closing(connect(self.path)) as conn:
            if write:
                with write_tx(conn):
                    yield conn
            else:
                yield conn

    def rows(self, sql, parameters=()):
        with self.connect() as conn:
            return conn.execute(sql, parameters).fetchall()

    def row(self, sql, parameters=()):
        with self.connect() as conn:
            return conn.execute(sql, parameters).fetchone()

    def snapshots(self, attempt_id):
        rows = self.rows("SELECT * FROM snapshots WHERE attempt_id = ? ORDER BY rowid", (attempt_id,))
        return {r["phase"]: unpack_snapshot(r) for r in rows}
