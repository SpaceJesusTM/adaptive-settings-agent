"""Run and export a scripted A1–B4 rehearsal using disposable databases."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from _common import bootstrap_backend_imports, utf8_stdout

EXPERIMENTER = {"X-GamePlan-Actor": "experimenter"}
WINDOW = {"clientWindowId": "scripted-rehearsal"}
STUDIES = "/api/study/studies"
TASKS = {
    "A1": ("valorant", {"val.general.sensitivity_aim": 0.4}),
    "A2": ("valorant", {
        "val.video.material_quality": "high", "val.video.texture_quality": "high",
        "val.video.detail_quality": "high", "val.video.ui_quality": "high",
        "val.video.anti_aliasing": "msaa_4x", "val.video.anisotropic_filtering": "16x",
        "val.video.bloom": "on", "val.video.cast_shadows": "on",
    }),
    "A3": ("valorant", {
        "val.general.rotate": "fixed", "val.video.network_rtt": "text",
        "val.audio.overall_volume": 60, "val.general.minimap_zoom": 0.7,
    }),
    "A4": ("valorant", {"val.audio.overall_volume": 80}),
    "B1": ("cs2", {"cs2.kbmouse.mouse_sensitivity": 1.27, "cs2.audio.master_volume": 0.66}),
    "B2": ("cs2", {
        "cs2.video.msaa": "0", "cs2.video.global_shadow_quality": "0",
        "cs2.video.model_texture_detail": "0", "cs2.video.shader_detail": "0",
        "cs2.video.particle_detail": "0", "cs2.video.ambient_occlusion": "0",
        "cs2.video.vsync": "0", "cs2.video.nvidia_reflex": "1",
    }),
    "B3": ("cs2", {
        "cs2.game.radar_rotating": "1", "cs2.game.telemetry_ping": "2",
        "cs2.audio.master_volume": 0.4, "cs2.video.hud_edge_x": 0.85,
    }),
    "B4": ("cs2", {}),
}
EXPECTED_POINTS = {"A2": (2, 8), "A3": (0, 4), "A4": (0, 1), "B2": (2, 8), "B3": (0, 4), "B4": (0, 1)}


def json_ok(response):
    if not response.is_success:
        request = response.request
        raise RuntimeError(f"{request.method} {request.url.path} returned {response.status_code} {response.text}")
    return response.json()


def run_rehearsal(database_dir):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app
    from app.services import build_services

    settings = replace(get_settings(), db_path=database_dir / "developer.db", backup_dir=database_dir / "backups",
                       ollama_model="", agent_reasoning_mode="legacy", agent_discovery_policy="current")

    def unexpected_model(_settings):
        raise RuntimeError("Scripted rehearsal must never call a model")

    with TestClient(create_app(build_services(settings, model_factory=unexpected_model))) as client:
        study = json_ok(client.post(STUDIES, headers=EXPERIMENTER, json={
            "participantId": "SCRIPTED-REHEARSAL", "dataKind": "simulated_rehearsal", "notes": "Scripted rehearsal using synthetic actions and a disposable database.",
        }))
        study_path = f"{STUDIES}/{study['studyId']}"
        for task_id, (game, values) in TASKS.items():
            attempt = json_ok(client.post(f"{study_path}/tasks/{task_id}/attempts", json={}))
            headers = {"X-GamePlan-Workspace": attempt["workspaceId"], "X-GamePlan-Client-Window": WINDOW["clientWindowId"]}
            path = f"/api/study/attempts/{attempt['attemptId']}"
            json_ok(client.post(f"{path}/start", json=WINDOW))
            if values:
                changes = [{"settingId": setting, "value": value} for setting, value in values.items()]
                json_ok(client.post(f"/api/games/{game}/batch", headers=headers,
                                    json={"changes": changes, "clientRequestId": f"scripted-{task_id}"}))
            if task_id == "B4":
                history = json_ok(client.get("/api/games/cs2/history", headers=headers))
                volume_batch = next((batch for batch in history if
                                     [event["settingId"] for event in batch["events"]] == ["cs2.audio.master_volume"]), None)
                if volume_batch is None:
                    raise RuntimeError("B4 did not inherit a Master Volume history batch")
                json_ok(client.post(f"/api/history/{volume_batch['batchId']}/undo", headers=headers,
                                    json={"clientRequestId": "scripted-b4-undo"}))
            json_ok(client.post(f"{path}/finish", json={**WINDOW, "reason": "declared"}))
        export = json_ok(client.get(f"{study_path}/export", headers=EXPERIMENTER))
        return export


def validate(export):
    from app.study.export import reconstruct_committed

    attempts = export["attempts"]
    if [attempt["taskId"] for attempt in attempts] != list(TASKS):
        raise RuntimeError("The export does not contain all eight tasks in order")
    snapshots = {(row["attemptId"], row["phase"]): row for row in export["snapshots"]}
    scores = {row["taskId"]: row for row in export["scores"]}
    for attempt in attempts:
        task_id, attempt_id = attempt["taskId"], attempt["attemptId"]
        if attempt["status"] != "completed":
            raise RuntimeError(f"{task_id} finished with status {attempt['status']}")
        tables = export["attemptDatabases"][attempt_id]
        rebuilt = reconstruct_committed(snapshots[attempt_id, "initial"], snapshots[attempt_id, "final"],
                                        tables["change_events"], attempt["game"])
        if rebuilt != export["validation"]["reconstruction"][attempt_id] or not rebuilt["matches"]:
            raise RuntimeError(f"{task_id} could not be reconstructed from committed change events")
        if tables["agent_runs"]:
            raise RuntimeError(f"{task_id} unexpectedly started an AI run")
        score = scores[task_id]
        if task_id in EXPECTED_POINTS:
            if (score.get("initialPoints"), score.get("finalPoints")) != EXPECTED_POINTS[task_id]:
                raise RuntimeError(f"{task_id} scored {score.get('initialPoints')} to {score.get('finalPoints')}")
            if task_id in {"A3", "A4", "B3", "B4"} and not score.get("success"):
                raise RuntimeError(f"{task_id} had unintended changes or a mismatched target")
        elif score["scored"]:
            raise RuntimeError(f"{task_id} personal setup unexpectedly received a score")


def main():
    utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Export JSON path (default: a new directory under the system temp directory)")
    parser.add_argument("--keep-db", type=Path, help="Keep the rehearsal's simulator databases in this directory so "
                        "scripts/verify_study_export.py can check the export against them (default: discarded)")
    args = parser.parse_args()
    bootstrap_backend_imports()
    out = args.out or Path(mkdtemp(prefix="gameplan-scripted-rehearsal-")) / "study-export.json"
    try:
        if args.keep_db:
            args.keep_db.mkdir(parents=True, exist_ok=True)
            export = run_rehearsal(args.keep_db.resolve())
        else:
            with TemporaryDirectory(prefix="gameplan-rehearsal-db-") as database_dir:
                export = run_rehearsal(Path(database_dir))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(export, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        validate(json.loads(out.read_text(encoding="utf-8")))
    except Exception as exc:
        print(f"[FAIL] Scripted rehearsal failed. {exc}", file=sys.stderr)
        return 1
    print("[PASS] Scripted rehearsal completed 8 tasks and reconstructed 8 committed snapshots.")
    print(f"Export {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
