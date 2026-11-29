"""Camel-case study API and actor-specific response projections."""
from __future__ import annotations

from contextlib import AsyncExitStack, closing
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from ..domain.db import dumps
from ..domain.errors import Invalid
from .audit import CAPTURE_BYTES, sanitize
from .export import export_csv, export_study
from .repository import record_event
from .workspaces import (WINDOW_HEADER, WORKSPACE_HEADER, Workspace, actor_for,
                         require_experimenter)

router = APIRouter(prefix="/api/study", tags=["study"])
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
DataKind = Literal["participant", "simulated_rehearsal", "developer"]
FinishReason = Literal["declared", "cap", "abandoned", "experimenter_stop"]
NoteKind = Literal["note", "hint", "intervention", "interruption", "prompted_discovery", "navigation_probe"]
Timestamp = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=40)]


class StudyCreate(BaseModel):
    participantId: Identifier
    notes: Text | None = None
    dataKind: DataKind = "participant"


class Prepare(BaseModel):
    reason: Text | None = None
    sourceAttemptOverride: Identifier | bool | None = None


class MarkUnavailable(BaseModel):
    reason: Text


class Start(BaseModel):
    clientWindowId: Identifier


class Finish(Start):
    reason: FinishReason


class ClientEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    clientEventId: Identifier
    type: Identifier
    workspaceId: Identifier
    clientTs: Identifier
    payload: dict[str, Any]
    settingId: Identifier | None = None
    correlationId: Identifier | None = None
    clientWindowId: Identifier | None = None
    initiator: Literal["auto"] | None = None


class ClientQueueMeta(BaseModel):
    """Counts of event flushes that failed or events the browser queue had to drop since the last good batch."""
    reportId: Identifier
    failedFlushes: int = Field(default=0, ge=0, le=1_000_000)
    droppedEvents: int = Field(default=0, ge=0, le=1_000_000)


class EventBatch(BaseModel):
    events: list[ClientEvent] = Field(max_length=100)
    meta: ClientQueueMeta | None = None


class RecordLocation(BaseModel):
    taskId: Identifier | None = None
    attemptId: Identifier | None = None


class Note(RecordLocation):
    kind: NoteKind
    text: Text
    target: Identifier | None = None
    startTs: Timestamp | None = None
    endTs: Timestamp | None = None
    outcome: Identifier | None = None


class Assessment(RecordLocation):
    instrument: Identifier
    responses: dict[str, Any]


def _manager(request):
    return request.app.state.workspaces


@router.get("/protocol")
def protocol(request: Request):
    return _manager(request).public_protocol()


@router.post("/studies")
def create_study(body: StudyCreate, request: Request):
    require_experimenter(request)
    return _manager(request).create_study(body.participantId, body.notes, body.dataKind)


@router.get("/studies")
def list_studies(request: Request):
    require_experimenter(request)
    return [
        dict(studyId=row["study_id"], participantId=row["participant_id"],
             protocolVersion=row["protocol_version"], createdAt=row["created_at"], dataKind=row["data_kind"])
        for row in _manager(request).repo.rows("SELECT * FROM studies ORDER BY rowid")
    ]


@router.get("/studies/{studyId}")
async def get_study(studyId: str, request: Request):
    manager = _manager(request)
    manager.study(studyId)
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        return manager.study_view(studyId, experimenter=actor_for(request) == "experimenter")


@router.post("/studies/{studyId}/tasks/{taskId}/attempts")
async def prepare_attempt(studyId: str, taskId: str, request: Request, body: Prepare | None = None):
    manager = _manager(request)
    manager.study(studyId)
    body = body or Prepare()
    actor = actor_for(request)
    override = "default" if body.sourceAttemptOverride is True else body.sourceAttemptOverride or None
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        row = await manager.prepare(studyId, taskId, reason=body.reason, override=override, actor=actor)
        return manager.attempt_view(row, experimenter=actor == "experimenter", dependency=True)


@router.post("/studies/{studyId}/tasks/{taskId}/unavailable")
async def mark_unavailable(studyId: str, taskId: str, body: MarkUnavailable, request: Request):
    require_experimenter(request)
    manager = _manager(request)
    manager.study(studyId)
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        return await manager.mark_unavailable(studyId, taskId, body.reason)


@router.post("/attempts/{attemptId}/start")
async def start_attempt(attemptId: str, body: Start, request: Request):
    manager = _manager(request)
    workspace = Workspace.from_attempt(manager.attempt(attemptId))
    actor = actor_for(request)
    async with manager.lock(workspace):
        row = await manager.start(workspace, actor, body.clientWindowId)
        return manager.attempt_view(row, experimenter=actor == "experimenter")


@router.post("/attempts/{attemptId}/finish")
async def finish_attempt(attemptId: str, body: Finish, request: Request):
    if body.reason == "experimenter_stop":
        require_experimenter(request)
    manager = _manager(request)
    workspace = Workspace.from_attempt(manager.attempt(attemptId))
    actor = actor_for(request)
    async with manager.lock(workspace):
        row = await manager.finish(workspace, body.reason, actor, body.clientWindowId)
        return manager.attempt_view(row, experimenter=actor == "experimenter")


@router.get("/attempts/{attemptId}")
async def get_attempt(attemptId: str, request: Request):
    manager = _manager(request)
    workspace = Workspace.from_attempt(manager.attempt(attemptId))
    async with manager.lock(workspace):
        row = await manager.expire(workspace)
        return manager.attempt_view(row, experimenter=actor_for(request) == "experimenter")


@router.get("/attempts/{attemptId}/detail")
async def get_attempt_detail(attemptId: str, request: Request):
    require_experimenter(request)
    manager = _manager(request)
    workspace = Workspace.from_attempt(manager.attempt(attemptId))
    async with manager.lock(workspace):
        await manager.expire(workspace)
        return manager.detail(workspace)


@router.post("/events")
async def events(body: EventBatch, request: Request):
    manager = _manager(request)
    actor = actor_for(request)
    header = request.headers.get(WORKSPACE_HEADER)
    workspaces = {}
    for item in body.events:
        if header and header != item.workspaceId:
            raise Invalid("Client events must match the request workspace.")
        if len(dumps(item.payload).encode()) > CAPTURE_BYTES:
            raise Invalid("Client event payload is too large.")
        if item.workspaceId not in workspaces:
            workspaces[item.workspaceId] = manager.workspace(item.workspaceId)
    accepted = 0
    meta = body.meta
    async with AsyncExitStack() as stack:
        for study_id in sorted({w.study_id for w in workspaces.values()}):
            await stack.enter_async_context(manager.lock(Workspace(study_id)))
        for workspace_id, workspace in workspaces.items():
            await manager.expire(workspace)
            if workspace.attempt_id is None:
                with closing(manager.services(workspace).store.connect()) as conn:
                    session = manager.services(workspace).store.session(conn)
                workspaces[workspace_id] = Workspace(workspace.study_id, game=session["selectedGame"],
                                                    condition=session["condition"])
        late = {}
        for workspace_id, workspace in workspaces.items():
            late[workspace_id] = bool(workspace.attempt_id) and manager.attempt(workspace.attempt_id)["status"] in {
                "completed", "timed_out", "abandoned"}
        with manager.repo.connect(write=True) as conn:
            for item in body.events:
                keep_chat = manager.default.settings.store_chat_history
                payload = sanitize(item.payload, keep_chat=keep_chat)
                if late[item.workspaceId]:
                    payload = {**payload, "receivedAfterFinish": True}
                accepted += record_event(
                    conn, workspaces[item.workspaceId], event_type=item.type,
                    actor="system" if item.initiator == "auto" else actor,
                    source="client_auto" if item.initiator == "auto" else "ui",
                    client_window_id=item.clientWindowId or request.headers.get(WINDOW_HEADER, "")[:120] or None,
                    setting_id=item.settingId, correlation_id=item.correlationId, payload=payload,
                    client_ts=item.clientTs, client_event_id=item.clientEventId,
                )
            if meta and body.events and (meta.failedFlushes or meta.droppedEvents):
                record_event(
                    conn, workspaces[body.events[0].workspaceId], event_type="client_telemetry_gap", actor=actor,
                    source="ui", client_window_id=request.headers.get(WINDOW_HEADER, "")[:120] or None,
                    payload={"failedFlushes": meta.failedFlushes, "droppedEvents": meta.droppedEvents},
                    client_ts=body.events[0].clientTs, client_event_id=f"gap-{meta.reportId}",
                )
    return {"accepted": accepted, "duplicates": len(body.events) - accepted}


@router.post("/studies/{studyId}/notes")
async def add_note(studyId: str, body: Note, request: Request):
    require_experimenter(request)
    manager = _manager(request)
    manager.study(studyId)
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        return manager.add_note(studyId, body.taskId, body.attemptId, body.kind, body.text,
                                probe=body.model_dump(include={"target", "startTs", "endTs", "outcome"}, exclude_none=True))


@router.post("/studies/{studyId}/assessments")
async def add_assessment(studyId: str, body: Assessment, request: Request):
    manager = _manager(request)
    manager.study(studyId)
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        return manager.add_assessment(studyId, body.taskId, body.attemptId, body.instrument, body.responses,
                                      actor_for(request))


@router.get("/studies/{studyId}/export")
async def get_export(studyId: str, request: Request):
    require_experimenter(request)
    manager = _manager(request)
    manager.study(studyId)
    async with manager.lock(Workspace(studyId)):
        await manager.expire_study(studyId)
        return export_study(manager, studyId)


@router.get("/studies/{studyId}/export.csv")
async def get_csv(studyId: str, request: Request, table: Literal["attempts", "events", "scores", "proposalLedger"]):
    data = await get_export(studyId, request)
    return Response(export_csv(data, table), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="gameplan-{studyId}-{table}.csv"'})
