"""Study-system stress tests for the final acceptance pass (S1).

Every test asserts the *correct* behaviour. A test the current code fails is marked
``xfail(strict=True, reason="<defect id>")`` and the defect is described in
``docs/audit/final-study-acceptance/STRESS_TESTS.md``; assertions are never weakened to pass.
No Ollama: the chat model is the scripted fake from ``conftest``. Every database is a temp file.
"""
from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.config import get_settings
from app.domain.db import loads, now_iso
from app.main import create_app
from app.services import build_services
from app.study import repository
from app.study.export import reconstruct_committed
from app.study.scoring import score_attempt

from .conftest import FakeChatModel

EXP = {"X-GamePlan-Actor": "experimenter"}
WINDOW = {"clientWindowId": "w1"}
STUDIES = "/api/study/studies"
SENS = "val.general.sensitivity_aim"
VAL_VOL = "val.audio.overall_volume"
CS_VOL = "cs2.audio.master_volume"
TEXTURE = "val.video.texture_quality"
VSYNC = "cs2.video.vsync"
MSAA = "cs2.video.msaa"
PARTICLE = "cs2.video.particle_detail"


# --------------------------------------------------------------------------------------- fixtures


@pytest.fixture
def acc_app(tmp_path, monkeypatch, fake_model_holder, settings):
    monkeypatch.setenv("CSC2524_DB_PATH", str(tmp_path / "acc" / "developer.db"))
    get_settings.cache_clear()
    try:
        config = replace(settings, db_path=get_settings().db_path, backup_dir=tmp_path / "backups")
        factory = lambda _s: (fake_model_holder["model"], fake_model_holder["model"])  # noqa: E731
        yield create_app(build_services(config, model_factory=factory))
    finally:
        get_settings.cache_clear()


@pytest.fixture
def api(acc_app):
    with TestClient(acc_app) as client:
        yield client


class Clock:
    def __init__(self, monkeypatch):
        self.now = datetime.fromisoformat(now_iso())
        monkeypatch.setattr(repository, "clock", lambda: self.now)

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


# ----------------------------------------------------------------------------------------- helpers


def ok(response):
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def create(api, participant="R2"):
    return ok(api.post(STUDIES, json={"participantId": participant}, headers=EXP))


def prepare(api, study, task, body=None, actor=None):
    return api.post(f"{STUDIES}/{study['studyId']}/tasks/{task}/attempts", json=body or {}, headers=actor or {})


def apath(attempt):
    return f"/api/study/attempts/{attempt['attemptId']}"


def ws(attempt, *, experimenter=False):
    key = attempt["workspaceId"] if isinstance(attempt, dict) else attempt
    return {"X-GamePlan-Workspace": key, **(EXP if experimenter else {})}


def start(api, attempt):
    return ok(api.post(apath(attempt) + "/start", json=WINDOW))


def finish(api, attempt, reason="declared"):
    return ok(api.post(apath(attempt) + "/finish", json={**WINDOW, "reason": reason}))


def edit(api, attempt, game, sid, value, *, experimenter=False):
    return ok(api.put(f"/api/games/{game}/settings/{sid}", json={"value": value},
                      headers=ws(attempt, experimenter=experimenter)))


def detail(api, attempt):
    return ok(api.get(apath(attempt) + "/detail", headers=EXP))


def export(api, study):
    return ok(api.get(f"{STUDIES}/{study['studyId']}/export", headers=EXP))


def values(api, attempt, game, *, experimenter=True):
    return ok(api.get(f"/api/games/{game}/state", headers=ws(attempt, experimenter=experimenter)))["values"]


def val(api, attempt, game, sid):
    return values(api, attempt, game)[sid]["value"]


def run_task(api, study, task, edits=(), *, experimenter_edits=(), how="declared", body=None, actor=None):
    """Prepare, start, apply edits [(game, sid, value)], then finish. Returns the final attempt."""
    attempt = ok(prepare(api, study, task, body, actor))
    start(api, attempt)
    for game, sid, value in edits:
        edit(api, attempt, game, sid, value)
    for game, sid, value in experimenter_edits:
        edit(api, attempt, game, sid, value, experimenter=True)
    final = finish(api, attempt, how)
    return {**attempt, **final}


def reach(api, study, upto, *, no_volume=()):
    """Complete every task before ``upto``. Like a real run, A3/B3 change the volume and A4/B4 restore it,
    unless the exact task is listed in ``no_volume``. Returns {taskId: attempt}."""
    done = {}
    for task in ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"]:
        if task == upto:
            break
        edits = ()
        if task == "A3" and task not in no_volume:
            edits = [("valorant", VAL_VOL, 60)]
        elif task == "B3" and task not in no_volume:
            edits = [("cs2", CS_VOL, 0.4)]
        elif task == "A4":
            edits = [("valorant", VAL_VOL, 80)]
        elif task == "B4":
            edits = [("cs2", CS_VOL, 0.8)]
        done[task] = run_task(api, study, task, edits)
    return done


def timeout(api, clock, attempt, edits=()):
    """Start ``attempt``, apply edits, let the cap elapse and let the server finalise it lazily."""
    start(api, attempt)
    for game, sid, value in edits:
        edit(api, attempt, game, sid, value)
    deadline = datetime.fromisoformat(ok(api.get(apath(attempt)))["deadlineAt"])
    clock.now = deadline + timedelta(seconds=1)
    final = ok(api.get(apath(attempt)))
    assert final["status"] == "timed_out"
    return final


def get_task(api, study, task_id):
    view = ok(api.get(f"{STUDIES}/{study['studyId']}"))
    return next(t for t in view["tasks"] if t["taskId"] == task_id)


def attempt_tables(acc_app, attempt):
    manager = acc_app.state.workspaces
    services = manager.services(manager.workspace(attempt["workspaceId"]))
    out = {}
    with closing(services.store.connect()) as conn:
        for name in ("proposals", "proposal_items", "chat_messages", "preferences", "change_events",
                     "change_batches", "agent_runs", "personal_setup_facts"):
            out[name] = [dict(r) for r in conn.execute(f"SELECT * FROM {name}")]
    return out


def keys_and_strings(value, path=""):
    """Yield (path, key-or-None, str-value-or-None) for every key and string in a JSON-like value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield f"{path}.{key}", key, None
            yield from keys_and_strings(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from keys_and_strings(item, f"{path}[{index}]")
    elif isinstance(value, str):
        yield path, None, value


# ------------------------------------------------------------------------------- 1. time cap


def test_time_cap_marks_timed_out_at_deadline_and_keeps_committed_state_and_drafts_separate(api, acc_app, clock):
    study = create(api)
    reach(api, study, "B2")
    b2 = ok(prepare(api, study, "B2"))
    started = start(api, b2)
    cap = 300
    assert datetime.fromisoformat(started["deadlineAt"]) - datetime.fromisoformat(started["startedAt"]) == timedelta(seconds=cap)
    edit(api, b2, "cs2", VSYNC, "0")       # full credit
    edit(api, b2, "cs2", MSAA, "4")        # half credit
    draft = ok(api.post("/api/proposals", headers=ws(b2), json={
        "game": "cs2", "source": "rules",
        "items": [{"settingId": PARTICLE, "proposedValue": "0", "why": "uncommitted draft"}]}))
    assert draft["status"] == "pending"

    clock.advance(cap + 5)
    ended = ok(api.get(apath(b2)))                               # lazy finalisation on the next request
    assert ended["status"] == "timed_out" and ended["finishReason"] == "cap"
    assert ended["finishedAt"] == started["deadlineAt"], "timeout must be stamped at the deadline, not at the later request"

    late = api.put(f"/api/games/cs2/settings/{PARTICLE}", json={"value": "0"}, headers=ws(b2))
    assert late.status_code == 409 and late.json()["error"] == "attempt_not_active"
    assert api.post(f"/api/proposals/{draft['id']}/apply", headers=ws(b2), json={}).status_code == 409

    info = detail(api, b2)
    final = info["finalSnapshot"]
    assert final["values"][VSYNC] == "0" and final["values"][MSAA] == "4"
    assert final["values"][PARTICLE] != "0", "an unapplied draft must not be committed"
    assert [d["items"][0]["setting_id"] for d in final["pendingDrafts"]] == [PARTICLE]
    assert info["score"]["initialPoints"] == 2 and info["score"]["finalPoints"] == 3.5     # 2 + vsync 1 + msaa 0.5
    assert all(c["settingId"] != PARTICLE or c["finalPoints"] == 0 for c in info["score"]["criteria"])
    data = export(api, study)
    row = next(a for a in data["attempts"] if a["attemptId"] == b2["attemptId"])
    assert row["status"] == "timed_out" and row["elapsedMs"] == cap * 1000
    assert data["validation"]["reconstruction"][b2["attemptId"]]["matches"]
    assert [e["type"] for e in data["events"] if e["attempt_id"] == b2["attemptId"]].count("attempt_finished") == 1


# ------------------------------------------------------------- 2. timed-out prerequisite


def _timed_out_chain(api, clock, prerequisite):
    study = create(api)
    if prerequisite == "A1":
        source = timeout(api, clock, ok(prepare(api, study, "A1")), [("valorant", SENS, 0.61)])
        return study, source, "B1"
    run_task(api, study, "A1")
    if prerequisite == "A2":
        source = timeout(api, clock, ok(prepare(api, study, "A2")), [("valorant", TEXTURE, "med")])
        return study, source, "A3"
    run_task(api, study, "A2")
    source = timeout(api, clock, ok(prepare(api, study, "A3")), [("valorant", VAL_VOL, 60)])
    return study, source, "A4"


TIMED_OUT_XFAIL = pytest.mark.xfail(strict=True, reason="D-TIMEOUT-PREREQ: dependency requires status='completed'")


@pytest.mark.parametrize("prerequisite", [
    pytest.param("A1", marks=TIMED_OUT_XFAIL), pytest.param("A2", marks=TIMED_OUT_XFAIL),
    pytest.param("A3", marks=TIMED_OUT_XFAIL)])
def test_timed_out_prerequisite_commits_are_usable_and_labelled_not_blocked(api, clock, prerequisite):
    study, source, nxt = _timed_out_chain(api, clock, prerequisite)
    response = prepare(api, study, nxt)
    assert response.status_code == 200, f"{prerequisite} timed out; {nxt} should still be preparable: {response.text}"
    attempt = response.json()
    assert attempt["dependency"]["sourceAttemptIds"] == [source["attemptId"]]
    label = json.dumps(detail(api, attempt)["dependency"])
    assert "timed_out" in label, "the dependency must say the source attempt timed out, never pose as a clean completion"
    if prerequisite == "A3":
        assert detail(api, attempt)["dependency"]["recoveryTarget"] == 80


@pytest.mark.xfail(strict=True, reason="D-TIMEOUT-PREREQ: dependency requires status='completed'")
def test_experimenter_can_explicitly_select_a_timed_out_attempt_as_source(api, clock):
    study, source, nxt = _timed_out_chain(api, clock, "A2")
    response = prepare(api, study, nxt, {"reason": "A2 hit the cap", "sourceAttemptOverride": source["attemptId"]}, EXP)
    assert response.status_code == 200, response.text
    assert response.json()["dependency"]["sourceAttemptIds"] == [source["attemptId"]]


def test_timed_out_prerequisite_never_fakes_success(api, clock):
    """Whatever the policy, a timed-out exact task is never reported as a success it did not reach."""
    study = create(api)
    run_task(api, study, "A1")
    run_task(api, study, "A2")
    a3 = timeout(api, clock, ok(prepare(api, study, "A3")), [("valorant", VAL_VOL, 60)])
    score = detail(api, a3)["score"]
    assert a3["status"] == "timed_out"
    assert score["success"] is False and score["finalPoints"] == 1
    assert next(s for s in export(api, study)["scores"] if s["attemptId"] == a3["attemptId"])["status"] == "timed_out"


# ------------------------------------------------------------------- 3. A1 with zero changes


def test_a1_with_zero_changes_gives_b1_honest_abstention(api, acc_app):
    study = create(api)
    a1 = run_task(api, study, "A1")
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    dependency = detail(api, b1)["dependency"]
    assert dependency["status"] == "resolved" and dependency["sourceAttemptIds"] == [a1["attemptId"]]
    assert dependency["copiedEvents"] == []
    tables = attempt_tables(acc_app, b1)
    assert tables["change_events"] == tables["change_batches"] == []
    assert tables["preferences"] == tables["personal_setup_facts"] == tables["chat_messages"] == []
    profile = ok(api.get("/api/profile", headers=ws(b1)))
    assert profile["preferences"] == [] and profile["personalFacts"] == [] and profile["evidence"] == []
    assert profile["sessionGoals"] == {"valorant": [], "cs2": []}
    for row in profile["observed"]["keySettings"]:
        assert row["sourceKind"] == "default" and row["deliberate"] is False and row["manualEditCount"] == 0, row
    compare = ok(api.get("/api/cross-game/compare", params={
        "game": "cs2", "q": "Based on how I configured VALORANT, help me configure CS2 to suit my preferences"},
        headers=ws(b1)))
    assert compare["opportunities"] == [] and compare["observedSourceSettings"] == []
    assert compare["durablePriorities"] == []
    cards = ok(api.get("/api/games/cs2/relevant-now", headers=ws(b1)))
    for item in cards["items"]:
        assert item["crossGame"] is False, f"fabricated cross-game evidence: {item['label']}"
        assert item["kind"] == "inspect" or item["targetValue"] == item["currentValue"], \
            f"a change was suggested with no source evidence: {item['label']}"
        assert "no personal preference" in item["why"].lower() or "no saved" in item["why"].lower() or item["whyBasis"] == "official"


# ----------------------------------------------------------------------- 4. A1 retried


def test_a1_retry_uses_latest_completed_attempt_and_preserves_the_old_one(api, acc_app):
    study = create(api)
    first = run_task(api, study, "A1", [("valorant", SENS, 0.5)])
    before = detail(api, first)
    retry = run_task(api, study, "A1", [("valorant", SENS, 0.9)], body={"reason": "Participant wanted to redo"},
                     actor=EXP)
    assert retry["attemptId"] != first["attemptId"]
    b1 = ok(prepare(api, study, "B1"))
    assert b1["dependency"]["sourceAttemptIds"] == [retry["attemptId"]]
    assert val(api, b1, "valorant", SENS) == 0.9
    copied = detail(api, b1)["dependency"]["copiedEvents"]
    assert len(copied) == 1
    # the earlier attempt is untouched, still addressable, still completed
    assert detail(api, first)["finalSnapshot"] == before["finalSnapshot"]
    assert detail(api, first)["score"] == before["score"]
    assert ok(api.get(apath(first)))["status"] == "completed"
    assert val(api, first, "valorant", SENS) == 0.5
    data = export(api, study)
    assert {a["attemptId"] for a in data["attempts"]} >= {first["attemptId"], retry["attemptId"], b1["attemptId"]}
    row = next(a for a in data["attempts"] if a["attemptId"] == retry["attemptId"])
    assert row["restartReason"] == "Participant wanted to redo"


def test_a1_retry_that_is_not_completed_does_not_shadow_the_last_completed_attempt(api):
    study = create(api)
    first = run_task(api, study, "A1", [("valorant", SENS, 0.5)])
    retry = ok(prepare(api, study, "A1", {"reason": "second try"}, EXP))
    start(api, retry)
    edit(api, retry, "valorant", SENS, 0.95)
    finish(api, retry, "abandoned")
    b1 = ok(prepare(api, study, "B1"))
    assert b1["dependency"]["sourceAttemptIds"] == [first["attemptId"]]
    assert val(api, b1, "valorant", SENS) == 0.5


def test_experimenter_can_select_an_earlier_a1_attempt_for_b1(api):
    study = create(api)
    first = run_task(api, study, "A1", [("valorant", SENS, 0.5)])
    run_task(api, study, "A1", [("valorant", SENS, 0.9)], body={"reason": "redo"}, actor=EXP)
    assert prepare(api, study, "B1", {"sourceAttemptOverride": first["attemptId"]}).status_code == 403
    b1 = ok(prepare(api, study, "B1", {"reason": "Use first A1", "sourceAttemptOverride": first["attemptId"]}, EXP))
    assert b1["dependency"]["sourceAttemptIds"] == [first["attemptId"]]
    assert b1["dependency"]["status"] == "resolved"
    assert detail(api, b1)["dependency"]["override"] == "experimenter_selected_attempt"
    assert val(api, b1, "valorant", SENS) == 0.5
    events = [e for e in export(api, study)["events"] if e["type"] == "dependency_override"]
    assert events and events[-1]["actor"] == "experimenter"


# --------------------------------------------------------------------------- 5. isolation


def test_simultaneous_studies_free_exploration_and_attempt_switching_do_not_leak(api, acc_app):
    s1, s2 = create(api, "R2"), create(api, "R3")
    for study in (s1, s2):
        reach(api, study, "B2")
    b1_s1 = ok(prepare(api, s1, "B1", {"reason": "again"}, EXP))
    b1_s2 = ok(prepare(api, s2, "B1", {"reason": "again"}, EXP))
    start(api, b1_s1), start(api, b1_s2)
    free1, free2 = s1["freeWorkspaceId"], s2["freeWorkspaceId"]

    edit(api, b1_s1, "cs2", CS_VOL, 0.31)
    edit(api, b1_s2, "cs2", CS_VOL, 0.62)
    edit(api, free1, "cs2", CS_VOL, 0.11)
    edit(api, free2, "cs2", CS_VOL, 0.22)
    ok(api.put("/api/session", json={"condition": "adaptive"}, headers=ws(free1)))
    ok(api.post("/api/profile/preferences", headers=ws(free1), json={
        "dimension": "performance", "direction": "prioritize", "scope": "durable"}))
    proposal = ok(api.post("/api/proposals", headers=ws(free1), json={
        "game": "cs2", "source": "rules", "items": [{"settingId": VSYNC, "proposedValue": "0", "why": "free only"}]}))
    ok(api.get("/api/games/cs2/relevant-now", headers=ws(free1)))
    ok(api.post("/api/games/cs2/relevant-now/dismiss", headers=ws(free1),
                json={"settingId": "cs2.video.nvidia_reflex", "reason": "free only"}))

    assert val(api, b1_s1, "cs2", CS_VOL) == 0.31 and val(api, b1_s2, "cs2", CS_VOL) == 0.62
    assert val(api, free1, "cs2", CS_VOL) == 0.11 and val(api, free2, "cs2", CS_VOL) == 0.22
    for attempt in (b1_s1, b1_s2):
        tables = attempt_tables(acc_app, attempt)
        assert tables["proposals"] == tables["proposal_items"] == tables["preferences"] == []
        assert [r["setting_id"] for r in tables["change_events"]].count(CS_VOL) == 1
        assert ok(api.get("/api/games/cs2/proposals", headers=ws(attempt))) == []
        assert ok(api.get("/api/games/cs2/chat", headers=ws(attempt))) in ([], {"messages": []})
    assert ok(api.get("/api/profile", headers=ws(b1_s1)))["preferences"] == []
    dismissed = ok(api.get("/api/games/cs2/relevant-now", headers=ws(b1_s1)))
    assert "free only" not in json.dumps(dismissed)
    assert ok(api.get("/api/games/cs2/proposals", headers=ws(free2))) == []
    assert [p["id"] for p in ok(api.get("/api/games/cs2/proposals", headers=ws(free1)))] == [proposal["id"]]
    # developer DB (no header) is untouched by any of it
    developer = ok(api.get("/api/games/cs2/state"))["values"]
    assert developer[CS_VOL]["value"] not in (0.31, 0.62, 0.11, 0.22)
    # events never cross studies
    d1, d2 = export(api, s1), export(api, s2)
    assert {e["study_id"] for e in d1["events"]} == {s1["studyId"]}
    assert {e["study_id"] for e in d2["events"]} == {s2["studyId"]}
    blobs = json.dumps(d1["attemptDatabases"]) + json.dumps(d1["freeWorkspaceDatabase"])
    assert s2["studyId"] not in blobs and b1_s2["attemptId"] not in blobs


def test_free_exploration_chat_and_agent_runs_never_appear_in_a_task_attempt(api, acc_app, connected_ollama):
    study = create(api)
    run_task(api, study, "A1")
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    free = study["freeWorkspaceId"]
    ok(api.put("/api/session", json={"condition": "adaptive"}, headers=ws(free)))
    run = ok(api.post("/api/chat", headers=ws(free), json={"game": "cs2", "message": "free exploration secret question"}))
    for _ in range(50):
        if ok(api.get(f"/api/chat/runs/{run['runId']}", headers=ws(free)))["status"] != "running":
            break
        time.sleep(0.1)
    assert "free exploration secret question" in json.dumps(ok(api.get("/api/games/cs2/chat", headers=ws(free))))
    assert "free exploration secret question" not in json.dumps(ok(api.get("/api/games/cs2/chat", headers=ws(b1))))
    assert "free exploration secret question" not in json.dumps(ok(api.get("/api/games/cs2/chat")))
    assert attempt_tables(acc_app, b1)["agent_runs"] == []
    assert api.get(f"/api/chat/runs/{run['runId']}", headers=ws(b1)).status_code == 404 or \
        ok(api.get(f"/api/chat/runs/{run['runId']}", headers=ws(b1))).get("status") in (None, "unknown")


def test_switching_between_attempts_of_one_study_does_not_leak_proposals_or_values(api, acc_app):
    study = create(api)
    run_task(api, study, "A1", [("valorant", SENS, 0.77)])
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    ok(api.post("/api/proposals", headers=ws(b1), json={
        "game": "cs2", "source": "rules", "items": [{"settingId": VSYNC, "proposedValue": "0", "why": "b1 draft"}]}))
    finish(api, b1)
    b2 = ok(prepare(api, study, "B2"))
    assert ok(api.get("/api/games/cs2/proposals", headers=ws(b2))) == []
    assert ok(api.get(f"/api/games/cs2/state", headers=ws(b2)))["pendingProposalIds"] == []
    assert val(api, b2, "cs2", VSYNC) == "1", "B2 seed value, not the B1 draft target"
    assert attempt_tables(acc_app, b2)["chat_messages"] == []


# ------------------------------------------------------------------ 6. reload/resume, duplicates


def test_reload_mid_attempt_resumes_same_deadline_and_state_and_duplicate_calls_are_idempotent(api, acc_app, clock):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    first = start(api, a1)
    edit(api, a1, "valorant", SENS, 0.66)
    clock.advance(30)
    for _ in range(3):
        again = ok(api.post(apath(a1) + "/start", json={"clientWindowId": "w2"}))
        assert (again["startedAt"], again["deadlineAt"], again["status"]) == (first["startedAt"], first["deadlineAt"], "in_progress")
    # "reload": fresh TestClient, same app/DB, study view must resume the current attempt
    with TestClient(acc_app) as reloaded:
        task = get_task(reloaded, study, "A1")
        assert task["status"] == "in_progress" and task["currentAttemptId"] == a1["attemptId"]
        assert ok(reloaded.get(apath(a1)))["deadlineAt"] == first["deadlineAt"]
        assert val(reloaded, a1, "valorant", SENS) == 0.66
    done = finish(api, a1)
    for _ in range(3):
        assert finish(api, a1)["finishedAt"] == done["finishedAt"]
    assert ok(api.post(apath(a1) + "/start", json=WINDOW))["status"] == "completed", "Start after Finish must not reopen"
    types = [e["type"] for e in export(api, study)["events"] if e["attempt_id"] == a1["attemptId"]]
    assert types.count("attempt_started") == 1 and types.count("attempt_finished") == 1


def test_start_and_finish_racing_from_two_windows_yield_one_consistent_outcome(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    barrier = Barrier(4)

    def call(action):
        barrier.wait(timeout=5)
        body = {"clientWindowId": action, **({"reason": "declared"} if action == "finish" else {})}
        return api.post(apath(a1) + f"/{action}", json=body)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(call, ["start", "start", "finish", "finish"]))
    assert all(r.status_code in (200, 409) for r in results), [r.text for r in results]
    final = ok(api.get(apath(a1)))
    assert final["status"] in ("completed", "in_progress")
    types = [e["type"] for e in export(api, study)["events"] if e["attempt_id"] == a1["attemptId"]]
    assert types.count("attempt_started") == 1 and types.count("attempt_finished") <= 1


def test_finish_before_start_is_rejected_and_logs_nothing(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    response = api.post(apath(a1) + "/finish", json={**WINDOW, "reason": "declared"})
    assert response.status_code == 409 and response.json()["error"] == "attempt_not_active"
    assert ok(api.get(apath(a1)))["status"] == "prepared"


# --------------------------------------------------------------------- 7. late AI response


def _chat(api, attempt, message):
    return ok(api.post("/api/chat", headers=ws(attempt), json={"game": "cs2", "message": message}))


def _b2_with_chat(api, study):
    reach(api, study, "B2")
    b2 = ok(prepare(api, study, "B2"))
    start(api, b2)
    return b2


def test_cancellable_slow_model_cannot_land_proposal_or_setting_change_after_finish(api, acc_app, fake_model_holder,
                                                                                    connected_ollama):
    fake_model_holder["model"] = FakeChatModel(delay_s=1.5, compose_payloads=[LATE_PLAN])
    study = create(api)
    b2 = _b2_with_chat(api, study)
    before = values(api, b2, "cs2")
    run = _chat(api, b2, "I want the lowest latency possible, turn off v-sync")
    finish(api, b2)
    time.sleep(2.5)                                          # the slow model would have answered by now
    assert ok(api.get(f"/api/chat/runs/{run['runId']}", headers=ws(b2)))["status"] == "cancelled"
    tables = attempt_tables(acc_app, b2)
    assert tables["proposals"] == [] and values(api, b2, "cs2") == before
    data = export(api, study)
    assert any(e["type"] == "ai_run_cancelled_at_task_end" and e["correlation_id"] == run["runId"] for e in data["events"])
    assert all(not p["late_after_finish"] for p in data["attemptDatabases"][b2["attemptId"]]["proposals"])


LATE_PLAN = {"intent": "recommend", "reply": "Turn V-Sync off.", "goal_dimensions": ["performance"],
             "recommendations": [{"setting_id": VSYNC, "proposed_value": "0", "why_for_goal": "Lower latency.",
                                  "confidence": "high"}]}


class StubbornModel(FakeChatModel):
    """Ignores cancellation once: a worst-case provider call that still returns after Finish."""

    async def ainvoke(self, _messages):
        self.calls.append("plan")
        try:
            await asyncio.sleep(self.delay_s)
        except asyncio.CancelledError:
            await asyncio.sleep(self.delay_s)
        return AIMessage(content="READY")


def test_stubborn_model_control_stages_a_proposal_when_the_attempt_stays_open(api, acc_app, fake_model_holder,
                                                                              connected_ollama):
    """Positive control for the two late-AI tests: this scripted model really does stage a V-Sync proposal."""
    fake_model_holder["model"] = StubbornModel(delay_s=0.3, compose_payloads=[LATE_PLAN])
    study = create(api)
    b2 = _b2_with_chat(api, study)
    _chat(api, b2, "I want the lowest latency possible, turn off v-sync")
    time.sleep(1.5)
    assert [item["setting_id"] for item in attempt_tables(acc_app, b2)["proposal_items"]] == [VSYNC]


@pytest.mark.parametrize("delay", [1.0, 3.2])      # 3.2 s: the call outlives the runner's 5 s cancel grace period
def test_model_that_ignores_cancel_still_cannot_land_a_proposal_in_the_frozen_attempt(api, acc_app, fake_model_holder,
                                                                                      connected_ollama, delay):
    fake_model_holder["model"] = StubbornModel(delay_s=delay, compose_payloads=[LATE_PLAN])
    study = create(api)
    b2 = _b2_with_chat(api, study)
    before = values(api, b2, "cs2")
    run = _chat(api, b2, "I want the lowest latency possible, turn off v-sync")
    finish(api, b2)
    time.sleep(2 * delay + 1.5)
    tables = attempt_tables(acc_app, b2)
    assert tables["proposals"] == [], "a post-Finish proposal must not be persisted into the frozen attempt DB"
    assert values(api, b2, "cs2") == before
    assert detail(api, b2)["finalSnapshot"]["pendingDrafts"] == []
    run_row = next(r for r in tables["agent_runs"] if r["id"] == run["runId"])
    assert run_row["status"] == "cancelled", "the run row must not be rewritten as succeeded after Finish"


def _cap_passes_during_ai_run(api, fake_model_holder, monkeypatch):
    """The cap passes while a slow answer is in flight and nobody calls Finish (window closed or laptop asleep).
    The server only finalises lazily on the next request, by which time the answer has landed."""
    from datetime import timezone
    skew = [0.0]
    monkeypatch.setattr(repository, "clock", lambda: datetime.now(timezone.utc) + timedelta(seconds=skew[0]))
    fake_model_holder["model"] = FakeChatModel(delay_s=2.0, compose_payloads=[LATE_PLAN])
    study = create(api)
    reach(api, study, "B2")
    b2 = ok(prepare(api, study, "B2"))
    skew[0] = -(300 - 2.0)                      # Start now, with the deadline 2 real seconds away...
    start(api, b2)
    skew[0] = 0.0                               # ...then let real time run normally.
    before = values(api, b2, "cs2")
    run = _chat(api, b2, "I want the lowest latency possible, turn off v-sync")
    time.sleep(6.5)                             # deadline at ~2 s; the answer lands at ~4 s (plan + compose)
    assert ok(api.get(apath(b2)))["status"] == "timed_out"
    return study, b2, run, before


@pytest.mark.xfail(strict=True, reason="D-LATE-LAZY: runs are cancelled only when Finish/expiry is processed, so an "
                                       "answer that lands between the deadline and the next request is persisted")
def test_ai_answer_landing_after_the_cap_but_before_lazy_finalisation_is_not_persisted(
        api, acc_app, fake_model_holder, connected_ollama, monkeypatch):
    _study, b2, _run, before = _cap_passes_during_ai_run(api, fake_model_holder, monkeypatch)
    assert values(api, b2, "cs2") == before
    assert attempt_tables(acc_app, b2)["proposals"] == [], "a proposal created after the deadline must not land"


def test_ai_answer_landing_after_the_cap_is_labelled_late_and_never_scored_or_counted_as_a_draft(
        api, acc_app, fake_model_holder, connected_ollama, monkeypatch):
    study, b2, _run, before = _cap_passes_during_ai_run(api, fake_model_holder, monkeypatch)
    assert values(api, b2, "cs2") == before
    info = detail(api, b2)
    assert info["finalSnapshot"]["pendingDrafts"] == [], "a post-deadline proposal is not a participant draft"
    assert info["finalSnapshot"]["values"] == info["initialSnapshot"]["values"]
    assert info["score"]["finalPoints"] == info["score"]["initialPoints"]
    proposals = export(api, study)["attemptDatabases"][b2["attemptId"]]["proposals"]
    assert proposals and all(p["late_after_finish"] is True for p in proposals)


def test_proposal_persisted_after_finish_is_labelled_and_excluded_from_score(api, acc_app):
    study = create(api)
    b2 = _b2_with_chat(api, study)
    edit(api, b2, "cs2", VSYNC, "0")
    finish(api, b2)
    score = detail(api, b2)["score"]
    manager = acc_app.state.workspaces
    services = manager.services(manager.workspace(b2["workspaceId"]))
    finished_at = manager.attempt(b2["attemptId"])["finished_at"]
    late = (datetime.fromisoformat(finished_at) + timedelta(seconds=5)).isoformat(timespec="milliseconds")
    with closing(services.store.connect()) as conn:
        conn.execute("INSERT INTO proposals(id, game, source, status, created_at, updated_at) "
                     "VALUES ('late-ai', 'cs2', 'ai', 'pending', ?, ?)", (late, late))
    data = export(api, study)
    proposal = next(p for p in data["attemptDatabases"][b2["attemptId"]]["proposals"] if p["id"] == "late-ai")
    assert proposal["late_after_finish"] is True
    assert detail(api, b2)["score"] == score
    assert all(p["id"] != "late-ai" for d in detail(api, b2)["finalSnapshot"]["pendingDrafts"] for p in [d["proposal"]])


# ------------------------------------------------------------------ 8. pending proposals


def test_pending_proposals_at_finish_are_drafts_and_never_scored_as_success(api, acc_app):
    study = create(api)
    reach(api, study, "B3")
    b3 = ok(prepare(api, study, "B3"))
    start(api, b3)
    targets = [("cs2.game.radar_rotating", "1"), ("cs2.game.telemetry_ping", "2"), (CS_VOL, 0.4)]    # HUD edge is manual-only
    draft = ok(api.post("/api/proposals", headers=ws(b3), json={
        "game": "cs2", "source": "rules",
        "items": [{"settingId": sid, "proposedValue": value, "why": "staged, never applied"} for sid, value in targets]}))
    assert draft["status"] == "pending"
    finish(api, b3)
    info = detail(api, b3)
    assert info["score"]["success"] is False and info["score"]["finalPoints"] == 0
    assert len(info["finalSnapshot"]["pendingDrafts"]) == 1
    assert len(info["finalSnapshot"]["pendingDrafts"][0]["items"]) == 3
    assert info["finalSnapshot"]["values"] == info["initialSnapshot"]["values"]
    assert api.post(f"/api/proposals/{draft['id']}/apply", headers=ws(b3), json={}).status_code == 409
    data = export(api, study)
    row = next(p for p in data["attemptDatabases"][b3["attemptId"]]["proposals"] if p["id"] == draft["id"])
    assert row["status"] == "pending" and not row["late_after_finish"]
    assert all(c["finalPoints"] == 0 for c in info["score"]["criteria"])


# --------------------------------------------------------------- 9. experimenter intervention


def test_experimenter_intervention_is_attributed_and_excluded_from_participant_counts(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    edit(api, a1, "valorant", SENS, 0.7)
    edit(api, a1, "valorant", VAL_VOL, 55, experimenter=True)
    ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json={
        "attemptId": a1["attemptId"], "kind": "intervention", "text": "Fixed the volume for them"}))
    finish(api, a1)
    data = export(api, study)
    audits = [e for e in data["events"] if e["attempt_id"] == a1["attemptId"] and e["source"] == "api"
              and loads(e["payload_json"]).get("changeEventIds")]
    assert {(e["setting_id"], e["actor"]) for e in audits} == {(SENS, "participant"), (VAL_VOL, "experimenter")}
    participant_batches = {b for e in audits if e["actor"] == "participant"
                           for b in loads(e["payload_json"])["changeBatchIds"]}
    assert len(participant_batches) == 1
    notes = [e for e in data["events"] if e["type"] == "intervention" and e["source"] == "note"]
    assert notes and notes[0]["actor"] == "experimenter"
    # B1 receives only participant-attributed A1 history
    b1 = ok(prepare(api, study, "B1"))
    assert [m for m in detail(api, b1)["dependency"]["copiedEvents"]].__len__() == 1


@pytest.mark.xfail(strict=True, reason="D-SCORE-ACTOR: scores omit who made the scored change")
def test_experimenter_made_exact_changes_are_flagged_in_the_score(api):
    study = create(api)
    reach(api, study, "A3")
    a3 = ok(prepare(api, study, "A3"))
    start(api, a3)
    ok(api.post(f"/api/games/valorant/batch", headers=ws(a3, experimenter=True), json={"changes": [
        {"settingId": "val.general.rotate", "value": "fixed"}, {"settingId": "val.video.network_rtt", "value": "text"},
        {"settingId": VAL_VOL, "value": 60}, {"settingId": "val.general.minimap_zoom", "value": 0.7}]}))
    finish(api, a3)
    score = detail(api, a3)["score"]
    assert score["success"] is True      # committed values are what they are...
    assert "experimenter" in json.dumps(score), "...but the experimenter authorship must be visible in the score record"


# --------------------------------------------------------------- 10. missing recovery prerequisite


@pytest.mark.parametrize("task, game, sid, default_value", [
    ("A4", "valorant", VAL_VOL, 80), ("B4", "cs2", CS_VOL, 0.8)])
def test_missing_recovery_prerequisite_unavailable_path_and_labelled_unscored_default_override(api, task, game, sid,
                                                                                              default_value):
    study = create(api)
    reach(api, study, task, no_volume=("A3" if task == "A4" else "B3",))   # exact task done, volume never changed
    path = f"{STUDIES}/{study['studyId']}/tasks/{task}"
    blocked = prepare(api, study, task)
    assert blocked.status_code == 409 and blocked.json()["error"] == "dependency_missing"
    assert "reason" not in json.dumps(blocked.json()), "participant must not see internal reasons"
    assert prepare(api, study, task, actor=EXP).json()["details"]["reason"] == "volume_change_unavailable"

    unavailable = ok(api.post(path + "/unavailable", headers=EXP, json={"reason": "no volume change to recover"}))
    assert unavailable["status"] == "unavailable"
    assert get_task(api, study, task)["status"] == "unavailable"

    attempt = ok(prepare(api, study, task, {"reason": "demo only", "sourceAttemptOverride": "default"}, EXP))
    assert attempt["dependency"]["status"] == "overridden"
    start(api, attempt)
    assert val(api, attempt, game, sid) == default_value
    finish(api, attempt)
    info = detail(api, attempt)
    assert info["score"]["scored"] is False and "success" not in info["score"]
    assert info["dependency"]["status"] == "overridden" and info["dependency"]["copiedEvents"] == []
    data = export(api, study)
    row = next(s for s in data["scores"] if s["attemptId"] == attempt["attemptId"])
    assert row["scored"] is False and row["reason"] == "volume_history_unavailable"
    assert any(e["type"] == "dependency_override" and e["attempt_id"] == attempt["attemptId"] and e["actor"] == "experimenter"
               for e in data["events"])


@pytest.mark.xfail(strict=True, reason="D-TRIVIAL-RECOVERY: net-zero exact-task volume change gives an automatic recovery success")
def test_recovery_probe_with_nothing_to_recover_is_not_reported_as_a_success(api):
    study = create(api)
    run_task(api, study, "A1")
    run_task(api, study, "A2")
    run_task(api, study, "A3", [("valorant", VAL_VOL, 60), ("valorant", VAL_VOL, 80)])    # net: no change
    response = prepare(api, study, "A4")
    if response.status_code != 200:                                      # refusing the probe is acceptable
        assert response.json()["error"] == "dependency_missing"
        return
    a4 = response.json()
    start(api, a4)
    finish(api, a4)
    score = detail(api, a4)["score"]
    assert not (score.get("success") is True and score["initialPoints"] == score["maxPoints"]), \
        "the participant did nothing and A4 started at the target; this must not count as a recovery success"


# ------------------------------------------------------------------------------ 11. restart


def test_task_restart_keeps_earlier_attempt_results_and_scores_immutable(api, acc_app):
    study = create(api)
    run_task(api, study, "A1")
    first = run_task(api, study, "A2", [("valorant", TEXTURE, "high"), ("valorant", "val.video.detail_quality", "high")])
    snapshot_before = detail(api, first)
    export_before = export(api, study)
    score_row_before = next(s for s in export_before["scores"] if s["attemptId"] == first["attemptId"])
    assert score_row_before["finalPoints"] == 4                                  # 2 initial + texture 1 + detail 1

    second = ok(prepare(api, study, "A2", {"reason": "Participant asked to redo"}, EXP))
    start(api, second)
    edit(api, second, "valorant", TEXTURE, "med")
    finish(api, second)

    assert ok(prepare(api, study, "A2")) ["attemptId"] == second["attemptId"], "plain re-prepare returns the latest attempt"
    after = export(api, study)
    assert detail(api, first) == snapshot_before
    assert next(s for s in after["scores"] if s["attemptId"] == first["attemptId"]) == score_row_before
    assert next(s for s in after["scores"] if s["attemptId"] == second["attemptId"])["finalPoints"] == 2.5
    assert after["attemptDatabases"][first["attemptId"]] == export_before["attemptDatabases"][first["attemptId"]]
    # a finished attempt can still not be modified after the restart
    stale = api.put(f"/api/games/valorant/settings/{TEXTURE}", json={"value": "low"}, headers=ws(first))
    assert stale.status_code == 409
    assert val(api, first, "valorant", TEXTURE) == "high"
    assert get_task(api, study, "A2")["currentAttemptId"] == second["attemptId"]
    assert len(get_task(api, study, "A2")["attempts"]) == 2


# ------------------------------------------------------------------ 12. export after restart


def _stable(data):
    """Drop fields that legitimately depend on export time."""
    data = json.loads(json.dumps(data))
    data["manifest"].pop("exportedAt", None)
    return data


def test_export_after_server_restart_loses_nothing_and_still_validates(api, acc_app, settings, tmp_path,
                                                                        fake_model_holder, connected_ollama):
    study = create(api)
    reach(api, study, "B1")
    b1 = ok(prepare(api, study, "B1"))
    start(api, b1)
    edit(api, b1, "cs2", CS_VOL, 0.55)
    ok(api.post("/api/proposals", headers=ws(b1), json={
        "game": "cs2", "source": "rules", "items": [{"settingId": VSYNC, "proposedValue": "0", "why": "draft"}]}))
    ok(api.post("/api/study/events", json={"events": [{
        "clientEventId": "restart-ui-1", "workspaceId": b1["workspaceId"], "clientTs": now_iso(),
        "type": "menu_navigated", "payload": {"tabId": "audio"}}]}))
    ok(api.post(f"{STUDIES}/{study['studyId']}/assessments", json={"instrument": "pre", "responses": {"a": 1}}))
    ok(api.post(f"{STUDIES}/{study['studyId']}/notes", headers=EXP, json={"kind": "note", "text": "pre-restart"}))
    edit(api, study["freeWorkspaceId"], "cs2", CS_VOL, 0.15)
    # simulate a crash that leaves an orphaned running agent run in the attempt DB
    manager = acc_app.state.workspaces
    with closing(manager.services(manager.workspace(b1["workspaceId"])).store.connect()) as conn:
        conn.execute("INSERT INTO agent_runs(id, game, status, mode, started_at) VALUES ('orphan', 'cs2', 'running', 'local', ?)",
                     (now_iso(),))
    deadline = ok(api.get(apath(b1)))["deadlineAt"]

    config = replace(settings, db_path=acc_app.state.services.settings.db_path)
    factory = lambda _s: (fake_model_holder["model"], fake_model_holder["model"])  # noqa: E731
    with TestClient(create_app(build_services(config, model_factory=factory))) as rebuilt:
        assert ok(rebuilt.get(apath(b1)))["deadlineAt"] == deadline, "deadline must survive a restart"
        assert val(rebuilt, b1, "cs2", CS_VOL) == 0.55
        done = finish(rebuilt, b1)
        assert done["status"] == "completed"
        again = export(rebuilt, study)
        events = [e for e in again["events"] if e["attempt_id"] == b1["attemptId"]]
        assert any(e["type"] == "ai_run_cancelled_at_task_end" and e["correlation_id"] == "orphan" for e in events)
        assert any(e["client_event_id"] == "restart-ui-1" for e in events)
        assert again["notes"] and again["assessments"]
        assert again["freeWorkspaceDatabase"] is not None
        assert all(item is None or item["matches"] for item in again["validation"]["reconstruction"].values())
        assert len([s for s in again["snapshots"] if s["attemptId"] == b1["attemptId"]]) == 2
        third = export(rebuilt, study)
        assert _stable(third) == _stable(again), "two exports of a quiescent study must be identical"

    final_original = export(api, study)
    with TestClient(create_app(build_services(config, model_factory=factory))) as rebuilt_again:
        assert _stable(export(rebuilt_again, study)) == _stable(final_original), \
            "rebuilding the app on the same DB must reproduce the export exactly"


# ----------------------------------------------------------------- 13. buffered UI events


def _ui(event_id, workspace_id, **extra):
    return {"clientEventId": event_id, "workspaceId": workspace_id, "clientTs": now_iso(), "type": "menu_navigated",
            "payload": {"tabId": "audio"}, **extra}


def test_buffered_ui_events_after_finish_are_consistent_attributed_deduplicated_and_never_change_scores(api, acc_app):
    study = create(api)
    reach(api, study, "B2")
    b2 = ok(prepare(api, study, "B2"))
    start(api, b2)
    edit(api, b2, "cs2", VSYNC, "0")
    in_task = {"clientEventId": "ui-in-task", "workspaceId": b2["workspaceId"], "clientTs": now_iso(),
               "type": "menu_navigated", "payload": {"tabId": "video"}}
    ok(api.post("/api/study/events", headers=ws(b2), json={"events": [in_task]}))
    finish(api, b2)
    info_before = detail(api, b2)
    attempt_tables_before = attempt_tables(acc_app, b2)

    buffered = _ui("ui-buffered-after-finish", b2["workspaceId"])
    # delivered from the landing page (no workspace header), twice, and once more from a stale window
    assert ok(api.post("/api/study/events", json={"events": [buffered, buffered]})) == {"accepted": 1, "duplicates": 1}
    assert ok(api.post("/api/study/events", headers={"X-GamePlan-Client-Window": "stale"}, json={"events": [buffered]})) \
        == {"accepted": 0, "duplicates": 1}
    free = _ui("ui-free-after-nav", study["freeWorkspaceId"])
    assert ok(api.post("/api/study/events", json={"events": [free]}))["accepted"] == 1
    # a header that disagrees with the event's workspace is rejected, not silently re-attributed
    mismatch = api.post("/api/study/events", headers=ws(study["freeWorkspaceId"]),
                        json={"events": [_ui("ui-mismatch", b2["workspaceId"])]})
    assert mismatch.status_code in (400, 409, 422), mismatch.text

    data = export(api, study)
    rows = {e["client_event_id"]: e for e in data["events"] if e["client_event_id"]}
    assert rows["ui-buffered-after-finish"]["attempt_id"] == b2["attemptId"]
    assert rows["ui-buffered-after-finish"]["task_id"] == "B2" and rows["ui-buffered-after-finish"]["actor"] == "participant"
    assert rows["ui-free-after-nav"]["attempt_id"] is None and rows["ui-free-after-nav"]["workspace_id"] == study["freeWorkspaceId"]
    assert "ui-mismatch" not in rows
    finished_at = next(a for a in data["attempts"] if a["attemptId"] == b2["attemptId"])["finishedAt"]
    assert rows["ui-buffered-after-finish"]["ts_utc"] > finished_at and rows["ui-in-task"]["ts_utc"] <= finished_at
    after_detail = detail(api, b2)
    for frozen in ("initialSnapshot", "finalSnapshot", "score", "dependency"):
        assert after_detail[frozen] == info_before[frozen], f"{frozen} must not move"
    assert after_detail["eventsCount"] == info_before["eventsCount"] + 1       # only the one accepted buffered event
    assert attempt_tables(acc_app, b2) == attempt_tables_before
    assert data["validation"]["reconstruction"][b2["attemptId"]]["matches"]


@pytest.mark.xfail(strict=True, reason="D-EVENT-LATE-LABEL: post-Finish UI events carry no explicit 'after finish' label")
def test_post_finish_ui_events_carry_an_explicit_late_label(api):
    study = create(api)
    a1 = run_task(api, study, "A1")
    ok(api.post("/api/study/events", json={"events": [_ui("late-label-1", a1["workspaceId"])]}))
    row = next(e for e in export(api, study)["events"] if e["client_event_id"] == "late-label-1")
    assert "late" in row["payload_json"] or "afterFinish" in row["payload_json"] or "buffered" in row["payload_json"]


def test_events_for_an_unknown_workspace_are_rejected_without_recording_anything(api):
    study = create(api)
    response = api.post("/api/study/events", json={"events": [_ui("good", study["freeWorkspaceId"]),
                                                              _ui("bad", "attempt_does_not_exist")]})
    assert response.status_code == 404
    assert not [e for e in export(api, study)["events"] if e["client_event_id"] in ("good", "bad")], \
        "a rejected batch must be atomic: no partial recording"


# --------------------------------------------------------------- 14. recovery target scoring


def _recovery_inputs(registry, sid, target):
    task = {"kind": "recovery", "game": "cs2"}
    return task, {"recoverySettingId": sid}, {"status": "resolved", "recoveryTarget": target}


@pytest.mark.parametrize("final, success", [(0.8, True), (0.6, False), (0.4, False)])
def test_scoring_recovery_target_is_the_pre_exact_value_not_the_latest_intermediate_value(acc_app, final, success):
    registry = acc_app.state.services.registry
    task, rules, dependency = _recovery_inputs(registry, CS_VOL, 0.8)
    initial = {CS_VOL: 0.4, VSYNC: "0"}                       # B4 starts where B3 ended: 80% -> 60% -> 40%
    score = score_attempt(task, rules, initial, {**initial, CS_VOL: final}, [], registry, dependency)
    assert score["scored"] and score["maxPoints"] == 1 and score["initialPoints"] == 0
    assert score["success"] is success and score["finalPoints"] == (1 if success else 0)


def test_scoring_flags_collateral_changes_in_recovery(acc_app):
    registry = acc_app.state.services.registry
    task, rules, dependency = _recovery_inputs(registry, CS_VOL, 0.8)
    initial = {CS_VOL: 0.4, VSYNC: "0"}
    score = score_attempt(task, rules, initial, {CS_VOL: 0.8, VSYNC: "1"}, [], registry, dependency)
    assert score["finalPoints"] == 1 and score["success"] is False
    assert [c["settingId"] for c in score["unintendedFinalChanges"]] == [VSYNC]


def test_b3_80_to_60_to_40_then_b4_targets_80_end_to_end(api, acc_app):
    study = create(api)
    reach(api, study, "B3")
    b3 = ok(prepare(api, study, "B3"))
    start(api, b3)
    assert val(api, b3, "cs2", CS_VOL) == 0.8
    edit(api, b3, "cs2", CS_VOL, 0.6)
    edit(api, b3, "cs2", CS_VOL, 0.4)
    ok(api.post("/api/games/cs2/batch", headers=ws(b3), json={"changes": [
        {"settingId": "cs2.game.radar_rotating", "value": "1"}, {"settingId": "cs2.game.telemetry_ping", "value": "2"},
        {"settingId": "cs2.video.hud_edge_x", "value": 0.85}]}))
    finish(api, b3)
    assert detail(api, b3)["score"]["success"] is True

    b4 = ok(prepare(api, study, "B4"))
    info = detail(api, b4)
    assert info["dependency"]["recoveryTarget"] == 0.8, "rubric target is the value before the whole task, not 60%"
    copied = info["dependency"]["copiedEvents"]
    assert len(copied) == 2, "both volume changes are carried as history"
    history = ok(api.get("/api/games/cs2/history", headers=ws(b4)))
    chain = [(e["oldValue"], e["newValue"]) for row in history for e in row["events"] if e["settingId"] == CS_VOL]
    assert sorted(chain) == [(0.6, 0.4), (0.8, 0.6)]
    assert [e["settingId"] for row in history for e in row["events"]] == [CS_VOL, CS_VOL], "only volume events are copied"
    start(api, b4)
    assert val(api, b4, "cs2", CS_VOL) == 0.4

    edit(api, b4, "cs2", CS_VOL, 0.6)                                   # restoring to "the last previous value" is wrong
    finish(api, b4)
    wrong = detail(api, b4)["score"]
    assert wrong["success"] is False and wrong["finalPoints"] == 0

    b4_retry = ok(prepare(api, study, "B4", {"reason": "retry"}, EXP))
    start(api, b4_retry)
    edit(api, b4_retry, "cs2", CS_VOL, 0.8)
    finish(api, b4_retry)
    right = detail(api, b4_retry)["score"]
    assert right["success"] is True and right["finalPoints"] == 1
    assert detail(api, b4)["score"] == wrong, "the earlier recovery score is never overwritten"
    assert detail(api, b3)["score"]["success"] is True, "the B3 score is never overwritten by recovery"


def test_recovery_target_survives_a_return_and_re_change_of_the_volume(api):
    study = create(api)
    run_task(api, study, "A1")
    run_task(api, study, "A2")
    run_task(api, study, "A3", [("valorant", VAL_VOL, 60), ("valorant", VAL_VOL, 80), ("valorant", VAL_VOL, 40)])
    a4 = ok(prepare(api, study, "A4"))
    assert detail(api, a4)["dependency"]["recoveryTarget"] == 80
    assert len(detail(api, a4)["dependency"]["copiedEvents"]) == 3


# ------------------------------------------------------------------ 15. participant leakage

FORBIDDEN_KEYS = {"rubric", "rubricVersion", "seeds", "score", "scores", "recoveryTarget", "initialSnapshot", "finalSnapshot",
                  "copiedEvents", "sourceSnapshotIds", "task_boundary"}


def _scan(label, payload, problems):
    for path, key, string in keys_and_strings(payload):
        if key in FORBIDDEN_KEYS or key == "condition":
            problems.append(f"{label}: key {path}")
        if string in ("baseline", "adaptive"):
            problems.append(f"{label}: condition value at {path}")


def test_participant_study_payloads_do_not_leak_condition_rubric_or_other_tasks(api):
    study = create(api)
    problems = []
    _scan("protocol", ok(api.get("/api/study/protocol")), problems)
    a1 = ok(prepare(api, study, "A1"))
    _scan("prepare A1", a1, problems)
    _scan("start A1", start(api, a1), problems)
    _scan("study view", ok(api.get(f"{STUDIES}/{study['studyId']}")), problems)
    _scan("attempt", ok(api.get(apath(a1))), problems)
    _scan("finish A1", finish(api, a1), problems)
    reach_b = [ok(prepare(api, study, t)) for t in ["A2"]]
    _scan("prepare A2", reach_b[0], problems)
    task_ids = {t["taskId"] for t in ok(api.get("/api/study/protocol"))["tasks"]}
    assert len(task_ids) == 8
    assert not problems, problems


@pytest.mark.xfail(strict=True, reason="D-LEAK-SESSION: GET /api/session returns the study condition to participants")
def test_participant_session_endpoint_does_not_expose_the_condition(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    problems = []
    _scan("session", ok(api.get("/api/session", headers=ws(a1))), problems)
    assert not problems, problems


def test_participant_cannot_read_admin_traces_or_experimenter_endpoints(api):
    study = create(api)
    a1 = ok(prepare(api, study, "A1"))
    start(api, a1)
    for path in ("/api/admin/export", "/api/traces"):
        assert api.get(path, headers=ws(a1)).status_code == 404
    assert api.get(apath(a1) + "/detail").status_code == 403
    assert api.get(f"{STUDIES}/{study['studyId']}/export").status_code == 403
    assert api.get(STUDIES).status_code == 403
    assert api.post(f"{STUDIES}/{study['studyId']}/notes", json={"kind": "note", "text": "x"}).status_code == 403
    assert api.get("/api/profile", headers=ws(a1)).status_code == 409           # baseline: adaptive surfaces closed
    assert api.get("/api/games/valorant/history", headers=ws(a1)).json()["error"] == "baseline_condition"
    assert api.get("/api/games/valorant/relevant-now", headers=ws(a1)).status_code == 409
