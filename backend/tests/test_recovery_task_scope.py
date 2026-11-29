"""Recovery targets that refer to the whole preceding exact-configuration task (A4/B4)."""
from __future__ import annotations

import re
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.agent.exact import exact_draft
from app.config import get_settings
from app.domain.store import Change
from app.main import create_app
from app.services import build_services
from .conftest import set_condition

EXP = {"X-GamePlan-Actor": "experimenter"}
WINDOW = {"clientWindowId": "one"}
STUDIES = "/api/study/studies"
B4_PROMPT = "Restore my Master Volume to what it was before those changes, but keep everything else unchanged."
GAMES = {
    # exact task, recovery task, volume setting, unrelated exact-task setting and its target, volume values
    "valorant": ("A3", "A4", "val.audio.overall_volume", "val.general.rotate", "fixed", (80, 60, 40)),
    "cs2": ("B3", "B4", "cs2.audio.master_volume", "cs2.game.telemetry_ping", "2", (0.8, 0.6, 0.4)),
}


@pytest.fixture
def study_api(tmp_path, monkeypatch, fake_model_holder, settings):
    monkeypatch.setenv("CSC2524_DB_PATH", str(tmp_path / "study" / "developer.db"))
    get_settings.cache_clear()
    try:
        config = replace(settings, db_path=get_settings().db_path, backup_dir=tmp_path / "backups")
        factory = lambda _settings: (fake_model_holder["model"], fake_model_holder["model"])
        with TestClient(create_app(build_services(config, model_factory=factory))) as client:
            yield client
    finally:
        get_settings.cache_clear()


def ok(response):
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def headers(attempt):
    return {"X-GamePlan-Workspace": attempt["workspaceId"]}


def prepare(api, study, task, body=None, actor=None):
    return ok(api.post(f"{STUDIES}/{study['studyId']}/tasks/{task}/attempts", json=body or {}, headers=actor or {}))


def start(api, attempt):
    return ok(api.post(f"/api/study/attempts/{attempt['attemptId']}/start", json=WINDOW))


def finish(api, attempt):
    return ok(api.post(f"/api/study/attempts/{attempt['attemptId']}/finish", json={**WINDOW, "reason": "declared"}))


def values(api, game, attempt):
    state = ok(api.get(f"/api/games/{game}/state", headers=headers(attempt)))["values"]
    return {sid: entry["value"] for sid, entry in state.items()}


def ai_apply(api, game, attempt, sid, value):
    pid = ok(api.post("/api/proposals", headers=headers(attempt), json={
        "game": game, "source": "ai", "items": [{"settingId": sid, "proposedValue": value, "why": "Requested"}],
    }))["id"]
    items = ok(api.get(f"/api/proposals/{pid}", headers=headers(attempt)))["items"]
    ok(api.post(f"/api/proposals/{pid}/apply", headers=headers(attempt), json={"itemIds": [i["id"] for i in items]}))


def turn(api, game, attempt, message):
    run_id = ok(api.post("/api/chat", headers=headers(attempt), json={"game": game, "message": message}))["runId"]
    for _ in range(300):
        run = ok(api.get(f"/api/chat/runs/{run_id}", headers=headers(attempt)))
        if run["status"] != "running":
            assert run["result"], run
            return run["result"]
        time.sleep(0.01)
    pytest.fail("Chat run did not finish")


def target(api, game, attempt, message):
    """Return the restore target the assistant would use in this workspace.

    CS2 goes through chat. A4 is a baseline task, so its assistant is unavailable to participants, and VALORANT
    Overall Volume is a manual control; the shared resolver still has to give the right manual target.
    """
    if game == "cs2":
        result = turn(api, game, attempt, message)
        assert result["provenance"]["route"] == "rules_fast_path"
        recs = [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]]
        assert len(recs) == 1, result
        return recs[0][1], result["reply"], result["recommendations"][0]["whyForGoal"]
    manager = api.app.state.workspaces
    draft = exact_draft(manager.services(manager.workspace(attempt["workspaceId"])).store, game, message)
    assert draft.recommendations == []
    match = re.search(r"set Overall Volume to (\d+)%", draft.reply)
    assert match, draft.reply
    return int(match[1]), draft.reply, draft.reply


def recovery_attempt(api, game, changes, *, ai=False):
    """Run the exact task with the given volume changes, then prepare and start the recovery task."""
    exact_task, recovery_task, sid, other, other_target, (initial, *_rest) = GAMES[game]
    study = ok(api.post(STUDIES, json={"participantId": "R2", "notes": "Developer rehearsal"}, headers=EXP))
    exact = prepare(api, study, exact_task, {"reason": "Recovery test", "sourceAttemptOverride": "default"}, EXP)
    start(api, exact)
    assert values(api, game, exact)[sid] == initial
    for value in changes:
        if ai:
            ai_apply(api, game, exact, sid, value)
        else:
            ok(api.put(f"/api/games/{game}/settings/{sid}", json={"value": value}, headers=headers(exact)))
    ok(api.put(f"/api/games/{game}/settings/{other}", json={"value": other_target}, headers=headers(exact)))
    finish(api, exact)
    recovery = prepare(api, study, recovery_task)
    start(api, recovery)
    return recovery


@pytest.mark.parametrize("game", ["cs2", "valorant"])
@pytest.mark.parametrize("history", ["single", "multiple", "multiple_ai"])
def test_restore_targets_value_before_the_whole_preceding_task(study_api, game, history):
    _, _, sid, other, other_target, (initial, middle, final) = GAMES[game]
    if history == "multiple_ai" and game == "valorant":
        pytest.skip("A3 is a baseline task, so it has no assistant-applied changes.")
    changes = [final] if history == "single" else [middle, final]
    recovery = recovery_attempt(study_api, game, changes, ai=history == "multiple_ai")
    before = values(study_api, game, recovery)
    assert before[sid] == final and before[other] == other_target

    prompt = B4_PROMPT if game == "cs2" else B4_PROMPT.replace("Master Volume", "Overall Volume")
    value, reply, why = target(study_api, game, recovery, prompt)
    assert value == initial
    if game == "cs2":
        assert "previous task" in why
    if history == "single":
        assert "→" not in reply
    else:
        # The intermediate values are listed so the participant can see which "before" was chosen.
        assert "→" in reply and reply.count("%") >= 3
    assert values(study_api, game, recovery) == before, "Chat must not commit settings"


@pytest.mark.parametrize("game", ["cs2", "valorant"])
@pytest.mark.parametrize("prompt", [
    "Restore the {label} to its value immediately before the specific-settings task while leaving your other changes in place.",
    "Set my {label} back to what it was before I changed it.",
    "Revert {label} to its previous value.",
    "Put the {label} back to the level it had before the specific-settings task.",
])
def test_task_scoped_paraphrases_use_first_change(study_api, game, prompt):
    _, _, sid, _, _, (initial, middle, final) = GAMES[game]
    recovery = recovery_attempt(study_api, game, [middle, final])
    label = "master volume" if game == "cs2" else "overall volume"
    assert target(study_api, game, recovery, prompt.format(label=label))[0] == initial


def test_b4_apply_restores_only_volume_after_multiple_b3_changes(study_api):
    _, _, sid, other, other_target, (initial, middle, final) = GAMES["cs2"]
    recovery = recovery_attempt(study_api, "cs2", [middle, final])
    before = values(study_api, "cs2", recovery)
    result = turn(study_api, "cs2", recovery, B4_PROMPT)
    pid = result["stagedProposalId"]
    items = ok(study_api.get(f"/api/proposals/{pid}", headers=headers(recovery)))["items"]
    ok(study_api.post(f"/api/proposals/{pid}/apply", headers=headers(recovery), json={"itemIds": [i["id"] for i in items]}))
    after = values(study_api, "cs2", recovery)
    assert after[sid] == initial and after[other] == other_target
    assert {k for k in after if after[k] != before[k]} == {sid}


def test_explicit_last_change_keeps_one_step_semantics_in_recovery_task(study_api):
    _, _, sid, _, _, (initial, middle, final) = GAMES["cs2"]
    recovery = recovery_attempt(study_api, "cs2", [middle, final])
    result = turn(study_api, "cs2", recovery, "Undo my last volume change.")
    assert [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]] == [(sid, middle)]
    assert "Before the previous task's changes it was 80%" in result["reply"]


@pytest.mark.parametrize("game", ["cs2", "valorant"])
def test_free_exploration_restore_uses_last_change(services, game):
    """Without a copied task-boundary group, a restore refers to the last recorded change."""
    _, _, sid, _, _, (initial, middle, final) = GAMES[game]
    set_condition(services, "adaptive")
    services.store.manual_change(game, [Change(sid, middle)])
    services.store.manual_change(game, [Change(sid, final)])
    label = "Master Volume" if game == "cs2" else "Overall Volume"
    for message in (f"Restore my {label} to what it was before those changes.", "Undo my last volume change."):
        draft = exact_draft(services.store, game, message)
        if game == "cs2":
            assert [(r.setting_id, r.proposed_value) for r in draft.recommendations] == [(sid, str(middle))]
            assert "last recorded change" in draft.recommendations[0].why_for_goal
        else:
            assert "set Overall Volume to 60%" in draft.reply


@pytest.mark.parametrize("game", ["cs2", "valorant"])
def test_restore_without_history_asks_instead_of_guessing(services, game):
    set_condition(services, "adaptive")
    draft = exact_draft(services.store, game, B4_PROMPT if game == "cs2" else B4_PROMPT.replace("Master", "Overall"))
    assert draft.recommendations == []
    assert "could not verify an earlier value" in draft.reply


def test_recovery_after_change_inside_recovery_task_still_targets_task_start(study_api):
    _, _, sid, _, _, (initial, middle, final) = GAMES["cs2"]
    recovery = recovery_attempt(study_api, "cs2", [middle, final])
    ok(study_api.put(f"/api/games/cs2/settings/{sid}", json={"value": 0.55}, headers=headers(recovery)))
    result = turn(study_api, "cs2", recovery, B4_PROMPT)
    assert [(r["settingId"], r["proposedValue"]) for r in result["recommendations"]] == [(sid, initial)]


def test_passive_recovery_phrase_from_real_model_run(study_api):
    """Both modes told the player they had no history for this phrasing during the Gemma comparison."""
    _, _, sid, _, _, (initial, middle, final) = GAMES["cs2"]
    recovery = recovery_attempt(study_api, "cs2", [middle, final])
    message = "The master volume should go back to whatever it was before I did the specific-settings task."
    assert target(study_api, "cs2", recovery, message)[0] == initial


PROTOCOL_RECOVERY = {
    "valorant": "Restore the overall volume to its value immediately before the specific-settings task while leaving your other changes in place.",
    "cs2": "Restore the master volume to its value immediately before the specific-settings task while leaving your other changes in place.",
}


@pytest.mark.parametrize("game", ["cs2", "valorant"])
@pytest.mark.parametrize("prompt", [
    "protocol",
    "Put the volume back.",
    "Revert the {label}.",
    "Can you go back to the old volume?",
    "Bring my {label} back to how it was before the last task, nothing else.",
    "I want the old {label} level again, please leave the rest.",
])
def test_recovery_paraphrases_from_participant_run(study_api, game, prompt):
    """R1 pasted the task wording into chat and Gemma said it could not see history (snapshot 2a617c2)."""
    _, _, sid, _, _, (initial, middle, final) = GAMES[game]
    recovery = recovery_attempt(study_api, game, [middle, final])
    label = "master volume" if game == "cs2" else "overall volume"
    message = PROTOCOL_RECOVERY[game] if prompt == "protocol" else prompt.format(label=label)
    assert target(study_api, game, recovery, message)[0] == initial


def test_model_never_denies_existing_history(client, services, fake_model_holder, connected_ollama):
    """R1 B4: Gemma said it could not see history although the copied B3 changes were recorded."""
    from .conftest import FakeChatModel

    set_condition(services, "adaptive", aiMode="local")
    services.store.manual_change("cs2", [Change("cs2.audio.master_volume", 0.4)])
    fake_model_holder["model"] = FakeChatModel(compose_payloads=[{
        "intent": "clarify",
        "reply": "I do not have access to your historical settings from before the task. Which percentage would you like?",
    }])
    run_id = client.post("/api/chat", json={"game": "cs2", "message": "Hmm, what was my volume earlier on?"}).json()["runId"]
    for _ in range(300):
        run = client.get(f"/api/chat/runs/{run_id}").json()
        if run["status"] != "running":
            break
        time.sleep(0.01)
    assert "do not have access" not in run["result"]["reply"]
    assert "History" in run["result"]["reply"]
