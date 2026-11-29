"""Serialize workspace requests against finish and record bounded API evidence."""
from __future__ import annotations

import json
import re
from contextlib import closing
from dataclasses import replace

from fastapi import Request
from fastapi.responses import JSONResponse

from ..domain.db import loads
from ..domain.errors import Conflict, DomainError, NotFound
from .fixtures import change_cursor, changes_between
from .repository import record_event, stamp
from .workspaces import WINDOW_HEADER, WORKSPACE_HEADER, actor_for, is_auto

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
CAPTURE_BYTES = 24_000
GAME_PATH = re.compile(r"^/api/games/([^/]+)/([^/]+)")
DISCOVER_PATH = re.compile(r"^/api/games/([^/]+)/relevant-now(/refresh)?$")
DISCOVER_BYTES = 500_000


def sanitize(value, *, keep_chat=True, depth=0):
    if isinstance(value, str):
        return value[:1000]
    if depth >= 6:
        return None
    if isinstance(value, dict):
        return {
            key[:100]: sanitize(item, keep_chat=keep_chat, depth=depth + 1)
            for key, item in list(value.items())[:48]
            if keep_chat or key.lower() not in {
                "message", "text", "chat", "reply", "goalexcerpt", "objectivetext", "why", "basedon",
                "rationale", "tradeoff", "userprompt", "assistantreply",
            }
        }
    if isinstance(value, list):
        return [sanitize(item, keep_chat=keep_chat, depth=depth + 1) for item in value[:60]]
    return value


class BoundedBody:
    def __init__(self):
        self.data = bytearray()
        self.truncated = False

    def append(self, data):
        remaining = CAPTURE_BYTES - len(self.data)
        self.truncated |= len(data) > remaining
        self.data.extend(data[:remaining])

    def summary(self, *, keep_chat=True):
        if self.truncated:
            return {"omitted": "body_too_large"}
        try:
            parsed = json.loads(self.data) if self.data else None
        except (ValueError, UnicodeError):
            return {"omitted": "not_json"}
        return sanitize(parsed, keep_chat=keep_chat)


def _guard(workspace, attempt, path, method, actor):
    if attempt is None:
        return
    if method in MUTATING and attempt["status"] != "in_progress":
        raise Conflict("This attempt is no longer open for settings changes.", code="attempt_not_active")
    if path in {"/api/admin/reset", "/api/admin/import"}:
        raise Conflict("Create a new task attempt to reset the workspace.", code="study_workspace_fixed")
    if actor != "experimenter" and path in {"/api/admin/export", "/api/traces"}:
        raise NotFound("Unknown endpoint")
    match = GAME_PATH.match(path)
    if match and match.group(1) != workspace.game:
        if method in MUTATING:
            raise Conflict("The game is fixed for this attempt.", code="study_workspace_fixed")
        if actor != "experimenter" and match.group(2) not in {"catalog", "search", "state"}:
            raise NotFound("Unknown endpoint")
    if method in MUTATING and path.startswith("/api/valorant/crosshair/") and workspace.game != "valorant":
        raise Conflict("The game is fixed for this attempt.", code="study_workspace_fixed")
    if method == "DELETE" and match and match.group(2) == "chat":
        raise Conflict("Chat is retained with the task attempt.", code="study_workspace_fixed")


class StudyAuditMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path.startswith("/api/study/"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        workspace_id = request.headers.get(WORKSPACE_HEADER)
        if not workspace_id:
            await self.app(scope, receive, send)
            return
        manager = scope["app"].state.workspaces
        try:
            workspace = manager.workspace(workspace_id)
        except DomainError as exc:
            await JSONResponse(exc.to_dict(), status_code=exc.status_code)(scope, receive, send)
            return

        async with manager.lock(workspace):
            try:
                attempt = await manager.expire(workspace)
                services = manager.services(workspace)
            except DomainError as exc:
                await JSONResponse(exc.to_dict(), status_code=exc.status_code)(scope, receive, send)
                return
            request.state.study_workspace = workspace
            request.state.workspace_services = services
            request.state.study_attempt = attempt
            method = request.method
            actor = actor_for(request)
            at = stamp()
            audit = method in MUTATING or (method == "GET" and (
                path.endswith("/search") or path == "/api/cross-game/compare"
            ))
            request_body, response_body = BoundedBody(), BoundedBody()
            discover = DISCOVER_PATH.match(path) if method in {"GET", "POST"} else None
            discover_body = bytearray()
            cursor = 0
            status = 500

            async def observe_receive():
                message = await receive()
                if audit:
                    request_body.append(message.get("body", b""))
                return message

            async def observe_send(message):
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                elif message["type"] == "http.response.body":
                    if audit:
                        response_body.append(message.get("body", b""))
                    if discover and len(discover_body) < DISCOVER_BYTES:
                        discover_body.extend(message.get("body", b""))
                await send(message)

            if method in MUTATING:
                with closing(services.store.connect()) as conn:
                    cursor = change_cursor(conn)
            try:
                try:
                    _guard(workspace, attempt, path, method, actor)
                except DomainError as exc:
                    await JSONResponse(exc.to_dict(), status_code=exc.status_code)(scope, observe_receive, observe_send)
                else:
                    await self.app(scope, observe_receive, observe_send)
            finally:
                if audit:
                    self._record(manager, workspace, services, request, request_body, response_body, status,
                                 cursor, at, actor)
                if discover and status == 200 and (attempt is None or attempt["status"] == "in_progress"):
                    self._record_discover(manager, workspace, services, discover.group(1), bytes(discover_body), at)

    @staticmethod
    def _record_discover(manager, workspace, services, game, body, at):
        """Log each newly generated Discover card set once, at the study layer, so offers can be joined to later actions."""
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError):
            return
        cards = [{"cardId": card.get("cardId"), "kind": card.get("kind"), "settingId": card.get("settingId")}
                 for card in (data.get("items") or []) if isinstance(card, dict)] if isinstance(data, dict) else []
        if not cards or game not in services.registry.games:
            return
        if not workspace.attempt_id:
            with closing(services.store.connect()) as conn:
                workspace = replace(workspace, game=game, condition=services.store.session(conn)["condition"])
        created = data.get("createdAt")
        last = manager.repo.row(
            "SELECT payload_json FROM study_events WHERE workspace_id = ? AND type = 'discover_offered' "
            "AND game = ? ORDER BY seq DESC LIMIT 1", (workspace.id, game))
        if last is not None:
            previous = loads(last["payload_json"])
            if previous.get("createdAt") == created and previous.get("cards") == cards:
                return
        with manager.repo.connect(write=True) as conn:
            record_event(conn, workspace, event_type="discover_offered", actor="system", source="audit", ts=at,
                         payload={"trigger": data.get("trigger"), "createdAt": created, "cards": cards})

    @staticmethod
    def _record(manager, workspace, services, request, request_body, response_body, status, cursor, at, actor):
        # Client-initiated automatic requests are system activity so effort counts can exclude them.
        source = "api"
        if is_auto(request):
            actor, source = "system", "client_auto"
        keep_chat = services.settings.store_chat_history
        body = request_body.summary(keep_chat=keep_chat)
        response = response_body.summary(keep_chat=keep_chat)
        body = body if isinstance(body, dict) else {}
        response = response if isinstance(response, dict) else {}
        keys = {"ok", "omitted", "status", "error", "runId", "batchId", "proposalId", "id", "noop",
                "idempotentReplay", "pendingCount", "game", "gameRevision", "stagedCount"}
        summary = {key: val for key, val in response.items() if key in keys}
        if isinstance(response.get("proposal"), dict):
            summary["proposalId"] = response["proposal"].get("id")
        if isinstance(response.get("batch"), dict):
            summary["batchId"] = response["batch"].get("batchId")
        with closing(services.store.connect()) as conn:
            events = changes_between(conn, cursor, change_cursor(conn)) if request.method in MUTATING else []
            if not workspace.attempt_id:
                session = services.store.session(conn)
                match = GAME_PATH.match(request.url.path)
                game = match.group(1) if match else summary.get("game") or body.get("game")
                workspace = replace(workspace, game=game if game in services.registry.games else session["selectedGame"],
                                    condition=session["condition"])
        single = events[0] if len(events) == 1 else None
        correlations = [summary.get("runId"), summary.get("proposalId"), summary.get("batchId"), body.get("clientRequestId")]
        correlation = next((value[:120] for value in correlations if isinstance(value, str) and value), None)
        with manager.repo.connect(write=True) as conn:
            record_event(
                conn, workspace, event_type="api_request", actor=actor, source=source, ts=at,
                client_window_id=request.headers.get(WINDOW_HEADER, "")[:120] or None,
                correlation_id=correlation,
                setting_id=single["setting_id"] if single else None,
                before=loads(single["old_value_json"]) if single else None,
                after=loads(single["new_value_json"]) if single else None,
                payload={"method": request.method, "route": request.url.path,
                         "query": sanitize(dict(request.query_params), keep_chat=keep_chat), "body": body,
                         "httpStatus": status, "response": summary,
                         "changeEventIds": [e["id"] for e in events],
                         "changeBatchIds": list(dict.fromkeys(e["batch_id"] for e in events))},
            )
