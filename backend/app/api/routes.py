"""HTTP API. All mutations go through the domain services; AI endpoints never write setting values."""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .. import __version__
from ..agent.health import describe_status, probe_ollama, reset_cache
from ..catalog.schema import DIMENSION_LABELS
from ..domain.cross_game import compare_cross_game
from ..domain.db import write_tx
from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.observations import build_observed_summary
from ..domain.profile import CONTEXT_EVENTS, PERSONAL_FACT_TYPES
from ..domain.scenarios import export_state, import_state, list_scenarios, reset, write_backup
from ..domain.store import Change
from ..services import Services
from ..study.workspaces import WORKSPACE_HEADER, actor_for, require_experimenter

router = APIRouter(prefix="/api")


def svc(request: Request) -> Services:
    workspace_id = request.headers.get(WORKSPACE_HEADER)
    if not workspace_id:
        return request.app.state.services
    manager = request.app.state.workspaces
    services = getattr(request.state, "workspace_services", None)
    return services if services is not None else manager.services(manager.workspace(workspace_id))


def attempt_workspace(request: Request):
    workspace = getattr(request.state, "study_workspace", None)
    return workspace if workspace and workspace.attempt_id else None


def participant_session(request: Request, session: dict[str, Any]) -> dict[str, Any]:
    """Participants in an attempt workspace learn which features exist, never the study condition."""
    if attempt_workspace(request) is None or actor_for(request) == "experimenter":
        return session
    adaptive = session.get("condition") == "adaptive"
    return {**{key: value for key, value in session.items() if key != "condition"},
            "features": {"history": adaptive, "adaptive": adaptive}}


def require_study_game(request: Request, game: str) -> None:
    workspace = attempt_workspace(request)
    if workspace and game != workspace.game:
        raise Conflict("The game is fixed for this attempt.", code="study_workspace_fixed")


def require_history_access(request: Request, services: Services, *, legacy_adaptive: bool = False) -> None:
    if request.headers.get(WORKSPACE_HEADER):
        if actor_for(request) != "experimenter":
            require_adaptive(services)
    elif legacy_adaptive:
        require_adaptive(services)


def require_workspace_batch(request: Request, services: Services, batch_id: str) -> None:
    workspace = attempt_workspace(request)
    if workspace:
        conn = services.store.connect()
        try:
            batch = conn.execute("SELECT game FROM change_batches WHERE id = ?", (batch_id,)).fetchone()
        finally:
            conn.close()
        if batch is None or batch["game"] != workspace.game:
            raise NotFound("Unknown history entry")


def require_adaptive(s: Services) -> None:
    conn = s.store.connect()
    try:
        if s.store.session(conn).get("condition") != "adaptive":
            raise Conflict("This feature is only available in the adaptive condition.", code="baseline_condition")
    finally:
        conn.close()


# ----------------------------------------------------------------------------------- models

class SessionUpdate(BaseModel):
    condition: Optional[Literal["baseline", "adaptive"]] = None
    selectedGame: Optional[Literal["valorant", "cs2"]] = None
    adaptationEnabled: Optional[bool] = None
    aiMode: Optional[Literal["local", "fallback"]] = None


class SettingChangeIn(BaseModel):
    value: Any
    expectedRevision: Optional[int] = None
    clientRequestId: Optional[str] = Field(default=None, max_length=80)


class BatchItem(BaseModel):
    settingId: str
    value: Any
    expectedRevision: Optional[int] = None


class BatchIn(BaseModel):
    changes: list[BatchItem] = Field(min_length=1, max_length=60)
    clientRequestId: Optional[str] = Field(default=None, max_length=80)
    label: Optional[str] = Field(default=None, max_length=120)


class UndoIn(BaseModel):
    clientRequestId: Optional[str] = Field(default=None, max_length=80)


class FlagIn(BaseModel):
    on: bool


class ProposalItemIn(BaseModel):
    settingId: str
    proposedValue: Any
    why: Optional[str] = Field(default=None, max_length=1200)
    tradeoff: Optional[str] = Field(default=None, max_length=1200)
    confidence: Optional[Literal["low", "medium", "high"]] = None
    dimensions: list[str] = Field(default_factory=list)
    basedOn: Optional[str] = Field(default=None, max_length=400)


class ProposalIn(BaseModel):
    game: Literal["valorant", "cs2"]
    source: Literal["ai", "fallback", "rules"]
    runId: Optional[str] = None
    title: Optional[str] = Field(default=None, max_length=120)
    plan: Optional[dict[str, Any]] = None
    items: list[ProposalItemIn] = Field(min_length=1, max_length=60)


class ItemEditIn(BaseModel):
    value: Any


class ApplyIn(BaseModel):
    itemIds: list[str] = Field(min_length=1, max_length=60)
    idempotencyKey: Optional[str] = Field(default=None, max_length=80)


class RejectIn(BaseModel):
    itemIds: Optional[list[str]] = None
    reason: Optional[str] = Field(default=None, max_length=200)


class ChatIn(BaseModel):
    game: Literal["valorant", "cs2"]
    message: str = Field(min_length=1, max_length=1000)
    uiState: dict[str, Any] = Field(default_factory=dict)
    scopeOverride: Optional[Literal["auto", "focused", "comprehensive"]] = None


class ContextEventIn(BaseModel):
    game: Literal["valorant", "cs2"]
    eventType: Optional[str] = None


class DismissIn(BaseModel):
    settingId: str
    reason: Optional[str] = Field(default=None, max_length=120)


class PreferenceIn(BaseModel):
    dimension: str
    direction: Literal["prioritize", "deprioritize"] = "prioritize"
    scope: Literal["durable", "session"] = "durable"
    source: Literal["user_explicit", "chat_confirmed"] = "user_explicit"
    game: Optional[Literal["valorant", "cs2"]] = None
    originGame: Optional[Literal["valorant", "cs2"]] = None
    note: Optional[str] = Field(default=None, max_length=200)


class PersonalFactIn(BaseModel):
    factKey: str
    valueText: str = Field(min_length=1, max_length=120)
    originGame: Optional[Literal["valorant", "cs2"]] = None
    sourceSettingId: Optional[str] = None
    source: Literal["user_explicit", "chat_confirmed"] = "user_explicit"
    note: Optional[str] = Field(default=None, max_length=200)


class DiscoverStageIn(BaseModel):
    cardId: str = Field(min_length=1, max_length=200)


class DiscoverCheckIn(BaseModel):
    checkId: str = Field(min_length=1, max_length=80)


class ResetIn(BaseModel):
    scenario: str = "default"
    mode: Literal["full", "ai_only"] = "full"


class CrosshairCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    copyFromCurrent: bool = True


class CrosshairRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class CrosshairImportIn(BaseModel):
    code: str = Field(min_length=3, max_length=600)
    name: Optional[str] = Field(default=None, max_length=40)


# ----------------------------------------------------------------------------------- meta

@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    s = svc(request)
    return {"ok": True, "version": __version__, "games": s.registry.games, "db": s.settings.db_path.name}


@router.get("/model/status")
async def model_status(request: Request, force: bool = False) -> dict[str, Any]:
    s = svc(request)
    if force:
        reset_cache()
    probe = await probe_ollama(s.settings, force=force)
    conn = s.store.connect()
    try:
        ai_mode = s.store.session(conn).get("aiMode", "local")
    finally:
        conn.close()
    return describe_status(probe, ai_mode)


@router.get("/session")
def get_session(request: Request) -> dict[str, Any]:
    s = svc(request)
    conn = s.store.connect()
    try:
        return participant_session(request, s.store.session(conn))
    finally:
        conn.close()


@router.put("/session")
def put_session(body: SessionUpdate, request: Request) -> dict[str, Any]:
    s = svc(request)
    workspace = attempt_workspace(request)
    if workspace:
        if body.selectedGame:
            require_study_game(request, body.selectedGame)
        if body.condition and body.condition != workspace.condition:
            raise Conflict("The condition is fixed for this attempt.", code="study_workspace_fixed")
        if body.adaptationEnabled is not None or body.aiMode is not None:
            require_experimenter(request)
    conn = s.store.connect()
    try:
        return participant_session(request, s.store.update_session(conn, **body.model_dump(exclude_none=True)))
    finally:
        conn.close()


@router.get("/games")
def games(request: Request) -> list[dict[str, Any]]:
    s = svc(request)
    out = []
    for g in s.registry.games:
        c = s.registry.catalog(g)
        out.append({"game": g, "displayName": c.displayName, "shortName": c.shortName, "catalogVersion": c.catalogVersion,
                    "settingCount": len(c.settings), "lastReviewed": c.lastReviewed})
    return out


@router.get("/games/{game}/catalog")
def catalog(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    return s.registry.catalog(game).model_dump()


@router.get("/games/{game}/state")
def game_state(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    conn = s.store.connect()
    try:
        workspace = attempt_workspace(request)
        if workspace and game != workspace.game and actor_for(request) != "experimenter":
            values = {setting.id: {"value": setting.sampleInitialValue, "revision": 0}
                      for setting in s.registry.settings(game) if setting.controlType != "preset"}
            for setting in s.registry.settings(game):
                if setting.controlType == "preset":
                    values[setting.id] = {"value": s.store.derive_preset(setting, values), "revision": 0, "derived": True}
            return {"game": game, "gameRevision": 0, "values": values, "pins": [], "locks": [],
                    "pendingProposalIds": [], "hardware": s.store.hardware(conn)}
        pending = [r["id"] for r in conn.execute("SELECT id FROM proposals WHERE game = ? AND status = 'pending' ORDER BY created_at",
                                                  (game,))]
        return {"game": game, "gameRevision": s.store.game_revision(conn, game), "values": s.store.values(conn, game),
                "pins": s.store.pins(conn, game), "locks": s.store.locks(conn, game), "pendingProposalIds": pending,
                "hardware": s.store.hardware(conn)}
    finally:
        conn.close()


@router.get("/games/{game}/search")
def search(game: str, request: Request, q: str = Query(min_length=1, max_length=80)) -> list[dict[str, Any]]:
    s = svc(request)
    s.store.require_game(game)
    words = [w for w in q.lower().split() if w]
    results = []
    for st in s.registry.settings(game):
        hay_label, hay_path, hay_desc = st.exactLabel.lower(), st.canonicalPath.lower(), st.description.lower()
        score = 0.0
        if q.lower() in hay_label:
            score += 10
        for w in words:
            score += 4 if w in hay_label else (2 if w in hay_path else (1 if w in hay_desc else 0))
        if words and all(w in hay_label + " " + hay_path for w in words):
            score += 3
        if score > 0:
            results.append((score, st.order, {"settingId": st.id, "label": st.exactLabel, "path": st.canonicalPath,
                                              "tabId": st.tabId, "subtabId": st.subtabId, "sectionId": st.sectionId}))
    results.sort(key=lambda t: (-t[0], t[1]))
    return [r for _, _, r in results[:12]]


# ----------------------------------------------------------------------------------- manual changes, history

def _sync_discover_event(s: Services, game: Optional[str], trigger: str) -> None:
    if not game:
        return
    conn = s.store.connect()
    try:
        sess = s.store.session(conn)
        adaptive = sess.get("condition") == "adaptive" and bool(sess.get("adaptationEnabled", True))
    finally:
        conn.close()
    if adaptive:
        s.relevant_now.sync_on_event(game, trigger)


@router.put("/games/{game}/settings/{setting_id}")
def change_setting(game: str, setting_id: str, body: SettingChangeIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    res = s.store.manual_change(game, [Change(setting_id, body.value, body.expectedRevision)],
                                client_request_id=body.clientRequestId)
    if not res.get("noop"):
        _sync_discover_event(s, game, "followup")
    return res


@router.post("/games/{game}/batch")
def change_batch(game: str, body: BatchIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    res = s.store.manual_change(game, [Change(c.settingId, c.value, c.expectedRevision) for c in body.changes],
                                client_request_id=body.clientRequestId, label=body.label)
    if not res.get("noop"):
        _sync_discover_event(s, game, "followup")
    return res


@router.get("/games/{game}/history")
def history(game: str, request: Request, limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
    s = svc(request)
    if attempt_workspace(request):
        require_history_access(request, s)
    return s.relevant_now.history(game, limit)


@router.post("/history/{batch_id}/undo")
def undo(batch_id: str, body: UndoIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_history_access(request, s)
    require_workspace_batch(request, s, batch_id)
    res = s.store.undo_batch(batch_id, client_request_id=body.clientRequestId)
    _sync_discover_event(s, res.get("game"), "undo")
    return res


@router.post("/history/{batch_id}/restage")
def restage_history(batch_id: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_history_access(request, s, legacy_adaptive=True)
    require_workspace_batch(request, s, batch_id)
    return s.proposals.restage_from_batch(batch_id)


@router.put("/games/{game}/pins/{setting_id}")
def pin(game: str, setting_id: str, body: FlagIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return {"pins": s.store.set_flag("pins", game, setting_id, body.on)}


@router.put("/games/{game}/locks/{setting_id}")
def lock(game: str, setting_id: str, body: FlagIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return {"locks": s.store.set_flag("locks", game, setting_id, body.on)}


# ----------------------------------------------------------------------------------- VALORANT crosshair profiles

@router.get("/valorant/crosshair/profiles")
def list_crosshair_profiles(request: Request) -> list[dict[str, Any]]:
    workspace = attempt_workspace(request)
    if workspace and workspace.game != "valorant" and actor_for(request) != "experimenter":
        return []
    return svc(request).crosshair.list()


@router.post("/valorant/crosshair/profiles")
def create_crosshair_profile(body: CrosshairCreateIn, request: Request) -> dict[str, Any]:
    return svc(request).crosshair.create(body.name, copy_from_current=body.copyFromCurrent)


@router.post("/valorant/crosshair/profiles/import")
def import_crosshair_profile(body: CrosshairImportIn, request: Request) -> dict[str, Any]:
    return svc(request).crosshair.import_code(body.code, body.name)


@router.post("/valorant/crosshair/profiles/{profile_id}/select")
def select_crosshair_profile(profile_id: str, request: Request) -> dict[str, Any]:
    return svc(request).crosshair.select(profile_id)


@router.patch("/valorant/crosshair/profiles/{profile_id}")
def rename_crosshair_profile(profile_id: str, body: CrosshairRenameIn, request: Request) -> dict[str, Any]:
    return svc(request).crosshair.rename(profile_id, body.name)


@router.delete("/valorant/crosshair/profiles/{profile_id}")
def delete_crosshair_profile(profile_id: str, request: Request) -> dict[str, Any]:
    return svc(request).crosshair.delete(profile_id)


@router.get("/valorant/crosshair/profiles/{profile_id}/export")
def export_crosshair_profile(profile_id: str, request: Request) -> dict[str, Any]:
    workspace = attempt_workspace(request)
    if workspace and workspace.game != "valorant" and actor_for(request) != "experimenter":
        raise NotFound("Unknown crosshair profile")
    return svc(request).crosshair.export_code(profile_id)


# ----------------------------------------------------------------------------------- proposals

@router.get("/games/{game}/proposals")
def list_proposals(game: str, request: Request, status: Optional[str] = None) -> list[dict[str, Any]]:
    return svc(request).proposals.list(game, status)


@router.post("/proposals")
def create_proposal(body: ProposalIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_study_game(request, body.game)
    require_adaptive(s)
    return s.proposals.create(
        body.game,
        source=body.source,
        run_id=body.runId,
        title=body.title,
        items=[i.model_dump() for i in body.items],
        plan=body.plan,
    )


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str, request: Request) -> dict[str, Any]:
    return svc(request).proposals.get(proposal_id)


@router.patch("/proposals/{proposal_id}/items/{item_id}")
def edit_item(proposal_id: str, item_id: str, body: ItemEditIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return s.proposals.edit_item(proposal_id, item_id, body.value)


@router.post("/proposals/{proposal_id}/items/{item_id}/rebase")
def rebase_item(proposal_id: str, item_id: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return s.proposals.rebase_item(proposal_id, item_id)


@router.post("/proposals/{proposal_id}/apply")
def apply_proposal(proposal_id: str, body: ApplyIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    res = s.proposals.apply(proposal_id, body.itemIds, body.idempotencyKey)
    batch_game = (res.get("batch") or {}).get("game") or (res.get("proposal") or {}).get("game")
    if not res.get("idempotentReplay"):
        _sync_discover_event(s, batch_game, "followup")
    return res


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: str, body: RejectIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    result = s.proposals.reject(proposal_id, body.itemIds, body.reason)
    if body.reason == "unstage" and (result.get("plan") or {}).get("discoverCard"):
        _sync_discover_event(s, result["game"], "followup")
    return result


# ----------------------------------------------------------------------------------- assistant

@router.post("/chat", status_code=202)
async def chat(body: ChatIn, request: Request) -> dict[str, Any]:
    require_study_game(request, body.game)
    return await svc(request).runner.start(
        body.game,
        body.message,
        body.uiState,
        scope_override=body.scopeOverride,
    )


@router.get("/chat/runs/{run_id}")
def run_status(run_id: str, request: Request) -> dict[str, Any]:
    return svc(request).runner.status(run_id)


@router.post("/chat/runs/{run_id}/cancel")
async def run_cancel(run_id: str, request: Request) -> dict[str, Any]:
    return await svc(request).runner.cancel(run_id)


@router.get("/games/{game}/chat")
def chat_thread(game: str, request: Request) -> list[dict[str, Any]]:
    s = svc(request)
    s.store.require_game(game)
    return s.runner.thread(game)


@router.delete("/games/{game}/chat")
def clear_chat(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    s.runner.clear_thread(game)
    return {"ok": True}


@router.get("/traces")
def traces(request: Request, game: Optional[str] = None, limit: int = Query(default=30, ge=1, le=200)) -> list[dict[str, Any]]:
    return svc(request).runner.traces(limit, game)


# ----------------------------------------------------------------------------------- relevant now & context

@router.get("/games/{game}/relevant-now")
def relevant_now(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    require_adaptive(s)
    conn = s.store.connect()
    try:
        enabled = s.store.session(conn).get("adaptationEnabled", True)
    finally:
        conn.close()
    if not enabled:
        return {"game": game, "items": [], "disabled": True, "updateAvailable": False}
    attempt = getattr(request.state, "study_attempt", None)
    if attempt is not None and attempt["status"] != "in_progress":
        return s.relevant_now.get(game)
    return s.relevant_now.ensure_first_visit(game)


@router.post("/games/{game}/relevant-now/refresh")
def relevant_now_refresh(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    require_adaptive(s)
    return s.relevant_now.refresh(game, "user_refresh")


@router.post("/games/{game}/relevant-now/dismiss")
def relevant_now_dismiss(game: str, body: DismissIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return s.relevant_now.dismiss(game, body.settingId, body.reason)


@router.post("/games/{game}/relevant-now/check")
def relevant_now_check(game: str, body: DiscoverCheckIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    require_adaptive(s)
    return s.relevant_now.mark_checked(game, body.checkId)


@router.post("/games/{game}/relevant-now/stage")
def relevant_now_stage(game: str, body: DiscoverStageIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    require_adaptive(s)
    return s.proposals.stage_discover(game, body.cardId, s.relevant_now)


@router.post("/games/{game}/relevant-now/onboarding/revisit")
def relevant_now_revisit_onboarding(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    require_adaptive(s)
    return s.relevant_now.revisit_onboarding(game)


@router.get("/cross-game/compare")
def cross_game_compare(
    request: Request,
    game: Literal["valorant", "cs2"] = "cs2",
    q: str = Query(min_length=1, max_length=200),
    sourceSensitivity: Optional[float] = None,
    sourceGame: Optional[Literal["valorant", "cs2"]] = None,
    targetGame: Optional[Literal["valorant", "cs2"]] = None,
) -> dict[str, Any]:
    s = svc(request)
    if attempt_workspace(request):
        require_study_game(request, game)
        if actor_for(request) != "experimenter":
            require_adaptive(s)
    conn = s.store.connect()
    try:
        return compare_cross_game(
            s.store,
            s.profile,
            conn,
            query=q,
            current_game=game,
            source_sensitivity=sourceSensitivity,
            source_game=sourceGame,
            target_game=targetGame,
        )
    finally:
        conn.close()


@router.get("/context-events")
def context_event_types() -> list[dict[str, Any]]:
    return [{"eventType": k, "label": v["label"], "dimensions": v["dimensions"], "simulated": True} for k, v in CONTEXT_EVENTS.items()]


@router.post("/context-events")
def set_context_event(body: ContextEventIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_study_game(request, body.game)
    require_adaptive(s)
    conn = s.store.connect()
    try:
        with write_tx(conn):
            s.profile.set_context(conn, body.game, body.eventType)
    finally:
        conn.close()
    return s.relevant_now.refresh(body.game, "context_event")


# ----------------------------------------------------------------------------------- profile

@router.get("/profile")
def profile(request: Request, game: Optional[Literal["valorant", "cs2"]] = None) -> dict[str, Any]:
    s = svc(request)
    if attempt_workspace(request) and actor_for(request) != "experimenter":
        require_adaptive(s)
        if game:
            require_study_game(request, game)
    conn = s.store.connect()
    try:
        active_game = game or s.store.session(conn).get("selectedGame", "valorant")
        return {
            "preferences": s.profile.preferences(conn),
            "personalFacts": s.profile.personal_facts(conn),
            "personalFactTypes": [{"id": k, **v} for k, v in PERSONAL_FACT_TYPES.items()],
            "sessionGoals": {g: s.profile.session_goals(conn, g) for g in s.registry.games},
            "conflicts": {g: s.profile.goal_preference_conflicts(conn, g) for g in s.registry.games},
            "context": {g: s.profile.active_context(conn, g) for g in s.registry.games},
            "evidence": s.profile.evidence(conn, 40),
            "dimensions": [{"id": k, "label": v} for k, v in DIMENSION_LABELS.items()],
            "observed": build_observed_summary(s.store, s.profile, conn, active_game),
        }
    finally:
        conn.close()


@router.post("/profile/personal-facts")
def add_personal_fact(body: PersonalFactIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    if body.originGame and body.sourceSettingId:
        s.store.require_setting(body.originGame, body.sourceSettingId)
    return s.profile.add_personal_fact(
        fact_key=body.factKey,
        value_text=body.valueText,
        origin_game=body.originGame,
        source_setting_id=body.sourceSettingId,
        source=body.source,
        note=body.note,
    )


@router.delete("/profile/personal-facts/{fact_id}")
def remove_personal_fact(fact_id: str, request: Request) -> dict[str, Any]:
    svc(request).profile.remove_personal_fact(fact_id)
    return {"ok": True}


@router.post("/profile/preferences")
def add_preference(body: PreferenceIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    require_adaptive(s)
    return s.profile.add_preference(dimension=body.dimension, direction=body.direction, scope=body.scope, source=body.source,
                                    game=body.game, origin_game=body.originGame or body.game, note=body.note)


@router.delete("/profile/preferences/{pref_id}")
def remove_preference(pref_id: str, request: Request) -> dict[str, Any]:
    svc(request).profile.remove_preference(pref_id)
    return {"ok": True}


@router.delete("/games/{game}/session-goals")
def clear_goals(game: str, request: Request) -> dict[str, Any]:
    s = svc(request)
    s.store.require_game(game)
    s.profile.clear_session_goals(game)
    _sync_discover_event(s, game, "goal_change")
    return {"ok": True}


# ----------------------------------------------------------------------------------- admin / study controls

@router.get("/admin/scenarios")
def scenarios(request: Request) -> list[dict[str, Any]]:
    return list_scenarios(svc(request).settings.scenario_dir)


@router.post("/admin/reset")
def admin_reset(body: ResetIn, request: Request) -> dict[str, Any]:
    s = svc(request)
    if any(True for _ in s.runner._game_run):  # noqa: SLF001 - refuse to reset under an active AI run
        raise Conflict("Wait for (or cancel) the running assistant request before resetting.", code="run_in_progress")
    return reset(s.store, s.settings.scenario_dir, s.settings.backup_dir, body.scenario, body.mode)


@router.get("/admin/export")
def admin_export(request: Request) -> dict[str, Any]:
    return export_state(svc(request).store)


@router.post("/admin/import")
async def admin_import(request: Request) -> dict[str, Any]:
    s = svc(request)
    data = await request.json()
    if not isinstance(data, dict):
        raise Invalid("Expected a JSON object")
    backup = write_backup(s.store, s.settings.backup_dir, "before_import")
    import_state(s.store, data)
    return {"ok": True, "backup": str(backup)}
