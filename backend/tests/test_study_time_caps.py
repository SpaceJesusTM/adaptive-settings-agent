from __future__ import annotations

import asyncio
import csv
import io
import runpy
import time
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.domain.db import dumps, loads
from app.main import create_app
from app.services import build_services
from app.study.repository import stamp
from .conftest import FakeChatModel
from .test_acceptance_stress import LATE_PLAN, MSAA, VSYNC, clock  # noqa: F401 (pytest fixture)
from .test_study_lifecycle import EXP, STUDIES, WINDOW, attempt_path, create, detail, edit, export, finish, ok, prepare, start, workspace


@pytest.fixture
def configured_app(monkeypatch, settings, fake_model_holder):
    def make(mode):
        monkeypatch.setenv("STUDY_TIME_CAPS", mode)
        get_settings.cache_clear()
        config = replace(settings, study_time_caps_enforced=get_settings().study_time_caps_enforced)
        return create_app(build_services(config, model_factory=lambda _: (fake_model_holder["model"],) * 2))

    yield make
    get_settings.cache_clear()


def test_uncapped_attempt_survives_restart_and_model_run_past_former_deadline(
    configured_app, settings, clock, connected_ollama, fake_model_holder,
):
    entered, release = Event(), Event()

    class HeldModel(FakeChatModel):
        async def ainvoke(self, messages):
            entered.set()
            assert await asyncio.to_thread(release.wait, 5)
            return await super().ainvoke(messages)

    fake_model_holder["model"] = HeldModel(compose_payloads=[LATE_PLAN])
    first = configured_app("disabled")
    with TestClient(first) as api:
        study = create(api)
        assert study["timeCapsEnforced"] is False
        for task in ("A1", "B1"):
            attempt = ok(prepare(api, study, task))
            start(api, attempt)
            finish(api, attempt)
        b2 = ok(prepare(api, study, "B2"))
        cap = first.state.workspaces.task("B2")["capSeconds"]
        started = start(api, b2)
        assert started["startedAt"] == stamp(clock.now) and started["deadlineAt"] is None
        assert b2["attemptId"] not in first.state.workspaces._timers
        clock.advance(1)

    restarted = configured_app("enforced")
    with TestClient(restarted) as api:
        assert b2["attemptId"] not in restarted.state.workspaces._timers
        current = ok(api.get(attempt_path(b2)))
        assert current["startedAt"] == started["startedAt"] and current["status"] == "in_progress"
        assert current["timeCapsEnforced"] is False and current["deadlineAt"] is None
        headers = workspace(b2)
        run = ok(api.post("/api/chat", headers=headers, json={
            "game": "cs2", "message": "I want the lowest latency possible, turn off v-sync",
        }))
        run_path = f"/api/chat/runs/{run['runId']}"
        try:
            assert entered.wait(3)
            clock.advance(cap + 4)
            assert ok(api.get(attempt_path(b2)))["status"] == "in_progress"
            premature = api.post(attempt_path(b2) + "/finish", json={**WINDOW, "reason": "cap"})
            assert premature.status_code == 409 and premature.json()["error"] == "attempt_cap_not_elapsed"
            assert ok(api.get(run_path, headers=headers))["status"] == "running"
            edit(api, b2, "cs2", MSAA, "0")
        finally:
            release.set()
        until = time.monotonic() + 5
        while run["status"] == "running" and time.monotonic() < until:
            run = ok(api.get(run_path, headers=headers))
            time.sleep(0.01)
        assert run["status"] == "succeeded" and run["result"]["stagedCount"] == 1, run
        proposal_id = run["result"]["stagedProposalId"]
        proposal = ok(api.get(f"/api/proposals/{proposal_id}", headers=headers))
        assert proposal["items"][0]["settingId"] == VSYNC
        ok(api.post(f"/api/proposals/{proposal_id}/apply", headers=headers, json={"itemIds": [proposal["items"][0]["id"]]}))

        assert finish(api, b2)["status"] == "completed"
        score = detail(api, b2)["score"]
        assert score["finalPoints"] == score["initialPoints"] + 2
        data = export(api, study)
        assert data["manifest"]["timeCapsEnforced"] is False and data["manifest"]["timeCapsMode"] == "disabled"
        attempt = next(row for row in data["attempts"] if row["taskId"] == "B2")
        assert attempt["deadlineAt"] is None and attempt["finishedAt"] == stamp(clock.now)
        assert attempt["elapsedMs"] == (cap + 5) * 1000
        assert not {"ai_run_cancelled_at_task_end", "ai_proposal_blocked_after_deadline"} & {e["type"] for e in data["events"]}
        csv_response = api.get(f"{STUDIES}/{study['studyId']}/export.csv?table=attempts", headers=EXP)
        csv_attempt = next(row for row in csv.DictReader(io.StringIO(csv_response.text)) if row["taskId"] == "B2")
        assert csv_attempt["deadlineAt"] == "" and csv_attempt["elapsedMs"] == str(attempt["elapsedMs"])

    verify = runpy.run_path(str(settings.project_root / "scripts/verify_study_export.py"))["verify"]
    result = verify(data, settings.db_path.parent, settings.project_root)
    assert result["studyDbCompared"] and result["errors"] == []


@pytest.mark.parametrize("legacy_manifest", [False, True])
def test_study_created_with_caps_enforces_after_switching_environment(configured_app, clock, legacy_manifest):
    first = configured_app("enforced")
    with TestClient(first) as api:
        study = create(api)
        a1 = ok(prepare(api, study, "A1"))
        if legacy_manifest:
            repo = first.state.workspaces.repo
            manifest = loads(first.state.workspaces.study(study["studyId"])["manifest_json"])
            del manifest["timeCapsEnforced"], manifest["timeCapsMode"]
            with repo.connect(write=True) as conn:
                conn.execute("UPDATE studies SET manifest_json=? WHERE study_id=?", (dumps(manifest), study["studyId"]))

    restarted = configured_app("disabled")
    with TestClient(restarted) as api:
        started = start(api, a1)
        cap = restarted.state.workspaces.task("A1")["capSeconds"]
        assert started["timeCapsEnforced"] is True
        assert started["deadlineAt"] == stamp(clock.now + timedelta(seconds=cap))
        clock.advance(cap + 1)
        assert finish(api, a1)["status"] == "timed_out"
        data = export(api, study)
        assert data["manifest"]["timeCapsEnforced"] is True and data["manifest"]["timeCapsMode"] == "enforced"
        attempt = data["attempts"][0]
        assert attempt["finishedAt"] == attempt["deadlineAt"] and attempt["elapsedMs"] == cap * 1000

    settings = restarted.state.services.settings
    verify = runpy.run_path(str(settings.project_root / "scripts/verify_study_export.py"))["verify"]
    assert verify(data, settings.db_path.parent, settings.project_root)["errors"] == []
    attempt["finishedAt"] = stamp(datetime.fromisoformat(attempt["deadlineAt"]) + timedelta(seconds=1))
    attempt["elapsedMs"] += 1000
    errors = verify(data, settings.db_path.parent, settings.project_root)["errors"]
    assert f"{attempt['attemptId']}: Elapsed time, cap or finish is inconsistent" in errors


@pytest.mark.parametrize("mode", ["off", "false", "0", " DISABLED "])
def test_uncapped_config_aliases(configured_app, mode):
    assert configured_app(mode).state.services.settings.study_time_caps_enforced is False
