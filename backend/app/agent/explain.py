"""Short, catalogue-grounded answers for common comparisons."""
from __future__ import annotations

import re

from ..domain.db import loads
from ..domain.values import display_value
from .schemas import AssistantDraft, DraftExplanation

_ASKING = re.compile(r"^\s*(?:(?:please|also)\s+)*(?:what\b|how\b|explain\b|compare\b|is\b|are\b|tell me\b|(?:can|could) you (?:explain|tell me))", re.I)


def _words(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def named_controls(store, game: str, text: str) -> list:
    """Match catalogue labels as whole token sequences, preferring a longer overlapping label."""
    words = " " + _words(text) + " "
    matches = [(s, _words(s.exactLabel)) for s in store.registry.settings(game)]
    found = [(s, label) for s, label in matches if len(label) >= 4 and f" {label} " in words]
    return [s for s, label in found if not any(f" {label} " in f" {other} " and other != label for _, other in found)]


def explanation_target(store, game: str, text: str, focused: str | None = None):
    if not _ASKING.search(text):
        return None
    matched = named_controls(store, game, text)
    if len(matched) == 1:
        return matched[0]
    if not matched and focused and re.search(r"\b(?:this|that) (?:setting|option|control)\b", text, re.I):
        return store.registry.setting(game, focused)
    return None


def comparison_draft(store, game: str, message: str) -> AssistantDraft | None:
    if not _ASKING.search(message) or re.search(r"\b(?:set|enable|disable|change|remember|configure|lock)\b", message, re.I):
        return None
    text = message.lower()
    if ("fps" in text or "frame rate" in text) and ("refresh rate" in text or re.search(r"\b(?:hz|hertz)\b", text)):
        return AssistantDraft(
            intent="explain",
            reply="FPS counts the frames the game renders each second. Refresh rate (Hz) counts how many times your display "
                  "can update each second, so a 240 Hz monitor can show at most 240 FPS. Your actual FPS still depends on "
                  "the scene, hardware and settings.",
        )
    if game == "cs2" and "ambient occlusion" in text and ("cast shadow" in text or "dynamic shadow" in text
                                                          or ("shadow" in text and "player" in text)):
        setting_ids = ["cs2.video.ambient_occlusion", "cs2.video.dynamic_shadows"]
        summary = ("Ambient Occlusion shades contacts and crevices so surfaces look less flat. Dynamic Shadows decides which "
                   "light sources make moving objects, such as players, cast shadows. Player shadows can be a visibility cue "
                   "indoors; ambient occlusion mainly adds depth and GPU work.")
    elif "texture quality" in text and "anisotropic filtering" in text and game == "valorant":
        setting_ids = ["val.video.texture_quality", "val.video.anisotropic_filtering"]
        summary = ("Texture Quality sets how much detail a surface texture stores. Anisotropic Filtering keeps that detail "
                   "clear at steep viewing angles, such as along a floor: textures supply the detail, filtering preserves it on screen.")
    elif game == "cs2" and "global shadow" in text and "dynamic shadow" in text:
        setting_ids = ["cs2.video.global_shadow_quality", "cs2.video.dynamic_shadows"]
        summary = (
            "Global Shadow Quality changes how shadows look. Dynamic Shadows controls which light sources make moving "
            "objects, such as players, cast shadows. Sun Only saves GPU work, but fewer indoor player shadows can remove "
            "a visibility cue."
        )
    else:
        return None

    explanations = [
        DraftExplanation(setting_id=s.id, explanation=s.description)
        for sid in setting_ids if (s := store.registry.setting(game, sid))
    ]
    return AssistantDraft(intent="explain", reply=summary, explanations=explanations,
                          navigate_to=explanations[0].setting_id if explanations else None)


def pending_status_draft(store, game: str, message: str) -> AssistantDraft | None:
    if not re.match(r"^\s*(?:did i|is|are|what is|has)\b", message, re.I):
        return None
    if not re.search(r"\b(?:staged|pending|review tray|waiting in|already applied)\b", message, re.I):
        return None
    targets = named_controls(store, game, message)
    if len(targets) != 1:
        return None
    setting = targets[0]
    conn = store.connect()
    try:
        current = display_value(setting, store.flat_values(conn, game).get(setting.id))
        rows = conn.execute(
            "SELECT i.proposed_value_json, i.edited_value_json FROM proposal_items i JOIN proposals p ON p.id = i.proposal_id "
            "WHERE p.game = ? AND p.status = 'pending' AND i.status = 'pending' AND i.setting_id = ?",
            (game, setting.id),
        ).fetchall()
    finally:
        conn.close()
    targets = list(dict.fromkeys(
        display_value(setting, loads(row["edited_value_json"] or row["proposed_value_json"])) for row in rows
    ))
    # Keep current (committed) and proposed (staged, not applied) values distinct and short.
    reply = f"{setting.exactLabel} is currently {current}. "
    if targets:
        reply += f"Staged in Changes but not applied yet: {', '.join(targets)}."
    else:
        reply += "Nothing is staged for it."
    return AssistantDraft(intent="explain", reply=reply, navigate_to=setting.id)
