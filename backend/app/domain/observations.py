"""Observation and evidence provenance helpers across VALORANT and CS2.

Separates four epistemic tiers without ever conflating defaults with user intent:
1. Automatically observed configuration (current simulated values & history)
2. Tentatively inferred behavioral patterns (manual edits aligned with a dimension)
3. Explicitly confirmed preferences / remembered facts (authoritative user intent)
4. Consequential setting changes (always initiated or applied by the user)
"""
from __future__ import annotations

import sqlite3
from typing import Any, Optional

from ..catalog.schema import DIMENSION_LABELS
from .db import loads
from .values import display_value, values_equal

GAME_NAMES = {"valorant": "VALORANT", "cs2": "CS2"}
STUDY_INSPECTION_KIND = "study_setting_inspection"

FACT_SETTING_MAP: dict[str, dict[str, str]] = {
    "mouse_sensitivity": {"valorant": "val.general.sensitivity_aim", "cs2": "cs2.kbmouse.mouse_sensitivity"},
    "push_to_talk_key": {"valorant": "val.controls.key_team_ptt", "cs2": "cs2.kbmouse.key_mic"},
    "voice_activation": {"valorant": "val.audio.party_voice_activation", "cs2": "cs2.audio.voice_mode"},
    "ping_key": {"valorant": "val.controls.key_ping", "cs2": "cs2.kbmouse.key_player_ping"},
    "crouch_walk_convention": {"valorant": "val.controls.key_crouch", "cs2": "cs2.kbmouse.duck_mode"},
    "crosshair_style": {"valorant": "val.crosshair.primary_color", "cs2": "cs2.crosshair.xhair_style"},
}

ONBOARDING_OBSERVATION_SPECS: list[dict[str, Any]] = [
    {
        "key": "mouse_sensitivity",
        "factKey": "mouse_sensitivity",
        "dimension": "comfort",
        "valorantId": "val.general.sensitivity_aim",
        "cs2Id": "cs2.kbmouse.mouse_sensitivity",
        "checkSuffix": "sens",
    },
    {
        "key": "push_to_talk_key",
        "factKey": "push_to_talk_key",
        "dimension": "communication",
        "valorantId": "val.controls.key_team_ptt",
        "cs2Id": "cs2.kbmouse.key_mic",
        "checkSuffix": "ptt",
    },
    {
        "key": "ping_key",
        "factKey": "ping_key",
        "dimension": "communication",
        "valorantId": "val.controls.key_ping",
        "cs2Id": "cs2.kbmouse.key_player_ping",
        "checkSuffix": "ping",
    },
]


def _values_match_text(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) <= 0.005
    except (TypeError, ValueError):
        return str(a or "").strip().lower() == str(b or "").strip().lower()


MANUAL_SOURCES = {"manual", "manual_batch"}
APPLIED_SOURCES = {"ai_applied", "fallback_applied", "rule_applied", "history_applied"}


def study_inspections(store, conn: sqlite3.Connection, game: str) -> list[dict[str, Any]]:
    """Read copied setting-level evidence independently of the committed-value ledger."""
    inspections = []
    for row in conn.execute(
        "SELECT setting_id, created_at, detail FROM evidence WHERE game=? AND kind=? ORDER BY rowid",
        (game, STUDY_INSPECTION_KIND),
    ):
        setting = store.registry.setting(game, row["setting_id"])
        if setting:
            inspections.append({
                **loads(row["detail"]),
                "settingId": setting.id, "label": setting.exactLabel, "game": game,
                "observedAt": row["created_at"], "strength": "weak",
                "sourceKind": STUDY_INSPECTION_KIND, "sourceLabel": "Inspected",
            })
    return inspections


def setting_observations(store, conn: sqlite3.Connection, game: str,
                         setting_id: Optional[str] = None) -> dict[str, dict[str, Any]]:
    """Classify the current uninterrupted sequence of edits for each setting."""
    values = store.values(conn, game)
    scenario = store.session(conn).get("scenario")
    histories: dict[str, list[sqlite3.Row]] = {}
    clause, params = (" AND e.setting_id = ?", (game, setting_id)) if setting_id else ("", (game,))
    for event in conn.execute(
        "SELECT e.*, b.source, b.session_id FROM change_events e JOIN change_batches b ON e.batch_id = b.id "
        f"WHERE e.game = ?{clause} ORDER BY e.revision_after, b.rowid, e.rowid", params
    ):
        histories.setdefault(event["setting_id"], []).append(event)

    observations = {}
    for setting in store.registry.settings(game):
        if setting_id and setting.id != setting_id:
            continue
        current = values.get(setting.id, {"value": None, "revision": 0})
        value = current["value"]
        matches_default = values_equal(value, setting.sampleInitialValue)
        events = histories.get(setting.id, [])
        latest = events[-1] if events else None
        if latest and (latest["revision_after"] != current["revision"]
                       or not values_equal(loads(latest["new_value_json"]), value)):
            latest = None

        kind, label = "default", "Current simulator default"
        edit_count = 0
        start_value = value
        if latest is None:
            if (not matches_default or
                    game == "valorant" and scenario in ("valorant_onboarding_to_cs2", "valorant_history_new_cs2")):
                kind, label = "scenario_seed", "Scenario or fixture configuration"
        elif latest["source"] in MANUAL_SOURCES:
            # A return to the value present before a series of manual edits supplies no net preference evidence.
            manual_run = []
            for event in reversed(events):
                if event["source"] not in MANUAL_SOURCES:
                    break
                if manual_run and not values_equal(loads(event["new_value_json"]), loads(manual_run[-1]["old_value_json"])):
                    break
                manual_run.append(event)
            edit_count = len(manual_run)
            start_value = loads(manual_run[-1]["old_value_json"])
            if values_equal(value, start_value):
                kind, label = "reverted", "Returned to the previous configuration"
            else:
                kind, label = "user_manual", "Set manually by you"
        elif latest["source"] == "undo":
            kind, label = "undo", "Restored via Undo"
        elif latest["source"] in APPLIED_SOURCES:
            kind, label = latest["source"], "Applied by you from suggestion"
        elif latest["source"] == "preset":
            kind, label = "preset", "Set by a preset"
        else:
            kind, label = "scenario_seed", "Scenario or fixture configuration"

        observations[setting.id] = {
            "settingId": setting.id, "game": game, "label": setting.exactLabel,
            "category": setting.category, "path": setting.canonicalPath, "controlType": setting.controlType,
            "value": value, "display": display_value(setting, value), "revision": current["revision"],
            "sourceKind": kind, "sourceLabel": label,
            "deliberate": kind == "user_manual" or kind in APPLIED_SOURCES,
            "manualEditCount": edit_count, "initialValue": start_value, "batchId": latest["batch_id"] if latest else None,
            "eventId": latest["id"] if latest else None, "updatedAt": latest["created_at"] if latest else None,
            "matchesDefault": matches_default,
        }
    return observations


def observe_setting(store, conn: sqlite3.Connection, game: str, setting_id: str) -> Optional[dict[str, Any]]:
    return setting_observations(store, conn, game, setting_id).get(setting_id)


def detect_fact_discrepancies(store, profile, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return mismatches where a remembered personal fact disagrees with live settings in that game."""
    facts = profile.personal_facts(conn)
    discrepancies: list[dict[str, Any]] = []
    for f in facts:
        fk = f["factKey"]
        origin_game = f.get("originGame")
        if not origin_game or fk not in FACT_SETTING_MAP or (fk == "crosshair_style" and not f["sourceSettingId"]):
            continue
        sid = FACT_SETTING_MAP[fk].get(origin_game)
        if not sid:
            continue
        obs = observe_setting(store, conn, origin_game, sid)
        if obs is None:
            continue
        if not _values_match_text(f["valueText"], obs["value"]) and not _values_match_text(f["valueText"], obs["display"]):
            gname = GAME_NAMES.get(origin_game, origin_game)
            discrepancies.append({
                "factId": f["id"],
                "factKey": fk,
                "label": f["label"],
                "savedValue": f["valueText"],
                "game": origin_game,
                "settingId": sid,
                "settingLabel": obs["label"],
                "liveValue": obs["value"],
                "liveDisplay": obs["display"],
                "liveSourceKind": obs["sourceKind"],
                "explanation": (
                    f"You previously saved {f['valueText']} as your preferred {gname} {f['label'].lower()}, "
                    f"but your current {gname} {obs['label']} is {obs['display']}."
                ),
            })
    return discrepancies


def longitudinal_signals(
    store, profile, conn: sqlite3.Connection, game: str, *, include_recent_observation: bool = False,
) -> list[dict[str, Any]]:
    """Look for repeated choices that still explain the current configuration."""
    rows = conn.execute(
        "SELECT e.setting_id, e.old_value_json, e.new_value_json, b.session_id, b.id AS batch_id "
        "FROM change_events e JOIN change_batches b ON b.id = e.batch_id "
        "JOIN setting_values v ON v.game = e.game AND v.setting_id = e.setting_id AND v.revision = e.revision_after "
        "WHERE e.game = ? AND b.source IN ('manual', 'manual_batch') AND b.undone_by_batch_id IS NULL "
        "ORDER BY b.created_at DESC, b.rowid DESC LIMIT 100",
        (game,),
    ).fetchall()
    explicit = {p["dimension"] for p in profile.applicable_preferences(conn, game)}
    observations = setting_observations(store, conn, game)
    supporting: dict[str, list[dict[str, Any]]] = {}
    contrary: set[str] = set()
    for row in rows:
        setting = store.registry.setting(game, row["setting_id"])
        obs = observations.get(row["setting_id"])
        if setting is None or not obs or obs["sourceKind"] != "user_manual":
            continue
        old, new = obs["initialValue"], obs["value"]
        for hint in setting.goalHints:
            was = any(values_equal(old, value) for value in hint.prefer)
            is_now = any(values_equal(new, value) for value in hint.prefer)
            if was and not is_now:
                contrary.add(hint.dimension)
            elif is_now and not was:
                supporting.setdefault(hint.dimension, []).append({
                    "settingId": setting.id, "label": setting.exactLabel, "sessionId": row["session_id"],
                    "batchId": row["batch_id"], "value": display_value(setting, new),
                })
    current_session = store.session(conn)["sessionId"] if include_recent_observation else None
    output = []
    for dim, evidence in supporting.items():
        settings = {e["settingId"] for e in evidence}
        sessions = {e["sessionId"] for e in evidence if e["sessionId"]}
        if dim in explicit or dim in contrary:
            continue
        repeated = len(settings) >= 2 and len(sessions) >= 2
        if not repeated:
            evidence = [e for e in evidence if current_session and e["sessionId"] == current_session]
            if not evidence:
                continue
            settings = {e["settingId"] for e in evidence}
            sessions = {current_session}
        changes = ", ".join(f"{e['label']} ({e['value']})" for e in evidence[:3])
        explanation = (
            f"Across {len(sessions)} sessions, you manually chose {changes}. These choices can support {DIMENSION_LABELS[dim]}."
            if repeated else f"You manually chose {changes} in this session. That can support {DIMENSION_LABELS[dim]}."
        )
        output.append({
            "dimension": dim, "dimensionLabel": DIMENSION_LABELS[dim], "game": game, "tentative": True,
            "explanation": explanation,
            "evidenceSettingIds": sorted(settings), "sessionCount": len(sessions),
        })
    return sorted(output, key=lambda item: (-item["sessionCount"], -len(item["evidenceSettingIds"]), item["dimension"]))


def build_observed_summary(store, profile, conn: sqlite3.Connection, current_game: str) -> dict[str, Any]:
    """Build a concise, epistemically honest 'What I've noticed' snapshot for UI and model context."""
    from .cross_game import cross_game_evidence

    other_game = "valorant" if current_game == "cs2" else "cs2"
    evidence = cross_game_evidence(store, profile, conn, other_game, current_game)
    key_settings: list[dict[str, Any]] = []

    for spec in ONBOARDING_OBSERVATION_SPECS:
        src_sid = spec["valorantId"] if other_game == "valorant" else spec["cs2Id"]
        tgt_sid = spec["valorantId"] if current_game == "valorant" else spec["cs2Id"]
        src_obs = evidence["sourceSettings"].get(src_sid)
        tgt_obs = evidence["targetSettings"].get(tgt_sid)
        if src_obs:
            key_settings.append(src_obs)
        if tgt_obs and (tgt_obs["deliberate"] or not src_obs or not _values_match_text(tgt_obs["display"], src_obs["display"])):
            key_settings.append(tgt_obs)

    represented = {row["settingId"] for row in key_settings}
    key_settings.extend(
        row for row in evidence["sourceSettings"].values()
        if row["sourceKind"] in {"user_manual", "reverted"} and row["settingId"] not in represented
    )
    sess = store.session(conn)
    batches = conn.execute(
        "SELECT id, game, source, label, created_at FROM change_batches "
        "WHERE session_id = ? AND source != 'reset' AND undone_by_batch_id IS NULL "
        "ORDER BY created_at DESC, rowid DESC LIMIT 6",
        (sess["sessionId"],),
    ).fetchall()

    recent_actions: list[dict[str, Any]] = []
    for b in batches:
        evs = conn.execute(
            "SELECT setting_id, new_value_json FROM change_events WHERE batch_id = ?",
            (b["id"],),
        ).fetchall()
        labels: list[str] = []
        for e in evs:
            s = store.registry.setting(b["game"], e["setting_id"])
            if not s:
                continue
            labels.append(s.exactLabel)
        recent_actions.append({
            "batchId": b["id"],
            "game": b["game"],
            "source": b["source"],
            "label": b["label"] or ", ".join(labels[:3]) or "Setting update",
            "count": len(evs),
            "createdAt": b["created_at"],
            "summary": (
                f"{'You changed' if b['source'] in ('manual', 'manual_batch', 'preset') else 'You applied'} "
                f"{b['label'] or ', '.join(labels[:2])} in {GAME_NAMES.get(b['game'], b['game'])}"
            ),
        })

    tentative_signals = longitudinal_signals(store, profile, conn, current_game, include_recent_observation=True)

    discrepancies = detect_fact_discrepancies(store, profile, conn)
    return {
        "keySettings": key_settings,
        "crossGameEvidence": {
            **evidence,
            "sourceSettings": {
                sid: row for sid, row in evidence["sourceSettings"].items()
                if row["sourceKind"] != "default"
            },
        },
        "recentActions": recent_actions[:4],
        "tentativeSignals": tentative_signals[:2],
        "discrepancies": discrepancies,
    }
