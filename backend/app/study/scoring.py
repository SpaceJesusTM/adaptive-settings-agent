"""Deterministic scores from committed settings and their change ledger."""
from __future__ import annotations

from ..domain.db import loads
from ..domain.values import values_equal

PROTECTED_TABS = {"audio", "controls", "crosshair", "kbmouse"}
PROTECTED_IDS = {
    "val.video.resolution", "val.video.aspect_ratio_method", "val.general.team_color_crosshair",
    "cs2.video.resolution", "cs2.video.aspect_ratio",
}


AGENT_SOURCES = {"ai_applied", "fallback_applied"}


def change_actor(event):
    """Who made a committed change: the experimenter, a participant who applied an AI proposal, or the participant."""
    if event.get("actor") == "experimenter":
        return "experimenter"
    if event.get("source") in AGENT_SOURCES:
        return "agent-applied"
    return "participant" if event.get("actor") == "participant" else "unknown"


def changed_by(events, setting_id):
    return list(dict.fromkeys(change_actor(e) for e in events if e["setting_id"] == setting_id))


def protected_settings(registry, game):
    return {
        setting.id for setting in registry.settings(game)
        if setting.controlType != "preset" and (
            setting.tabId in PROTECTED_TABS or setting.id in PROTECTED_IDS
            or (setting.tabId == "general" and setting.sectionId == "mouse")
        )
    }


def score_attempt(task, rubric, initial, final, events, registry, dependency, *, interventions=0):
    kind = task["kind"]
    source_status = dependency.get("sourceStatus")
    if kind == "personal":
        return {"kind": kind, "scored": False, "sourceStatus": source_status}
    if kind == "recovery":
        if dependency["status"] != "resolved":
            return {"kind": kind, "scored": False, "reason": "volume_history_unavailable",
                    "sourceStatus": source_status}
        criteria = [{"settingId": rubric["recoverySettingId"], "full": [dependency["recoveryTarget"]], "partial": []}]
    else:
        criteria = rubric["criteria"]
    expected = {c["settingId"] for c in criteria}
    changed = [
        {"settingId": sid, "before": value, "after": final[sid]}
        for sid, value in sorted(initial.items()) if not values_equal(value, final[sid])
    ]

    def points(value, criterion):
        if any(values_equal(value, target) for target in criterion["full"]):
            return 1
        return 0.5 if any(values_equal(value, target) for target in criterion["partial"]) else 0

    items = []
    for criterion in criteria:
        sid = criterion["settingId"]
        actors = changed_by(events, sid)
        items.append({"settingId": sid, "before": initial[sid], "after": final[sid],
                      "initialPoints": points(initial[sid], criterion),
                      "finalPoints": points(final[sid], criterion),
                      "changedBy": actors, "experimenterAssisted": "experimenter" in actors})
    maximum = len(items)
    before = sum(c["initialPoints"] for c in items)
    after = sum(c["finalPoints"] for c in items)
    result = {
        "kind": kind, "scored": True, "maxPoints": maximum, "initialPoints": before, "finalPoints": after,
        "initialPercent": before * 100 / maximum, "finalPercent": after * 100 / maximum,
        "pointGain": after - before, "initialFullCount": sum(c["initialPoints"] == 1 for c in items),
        "initialPartialCount": sum(c["initialPoints"] == 0.5 for c in items),
        "fullCount": sum(c["finalPoints"] == 1 for c in items),
        "partialCount": sum(c["finalPoints"] == 0.5 for c in items), "criteria": items,
        "finalChanges": changed, "sourceStatus": source_status,
        "experimenterAssisted": interventions > 0 or any(change_actor(e) == "experimenter" for e in events),
    }
    if kind == "goal":
        protected = protected_settings(registry, task["game"])
        result["protectedSettingViolations"] = [c for c in changed if c["settingId"] in protected]
        result["processViolations"] = [
            {"settingId": e["setting_id"], "eventId": e["id"], "batchId": e["batch_id"],
             "source": e["source"], "actor": e.get("actor"),
             "before": loads(e["old_value_json"]), "after": loads(e["new_value_json"]),
             "restoredByFinish": values_equal(initial[e["setting_id"]], final[e["setting_id"]])}
            for e in events if e["setting_id"] in protected
        ]
    else:
        result["unintendedFinalChanges"] = [c for c in changed if c["settingId"] not in expected]
        result["success"] = after == maximum and not result["unintendedFinalChanges"]
        if kind == "recovery":
            changes = [e for e in events if e["setting_id"] in expected]
            result["method"] = changes[-1]["source"] if changes else None
            result["methodActor"] = change_actor(changes[-1]) if changes else None
    return result
