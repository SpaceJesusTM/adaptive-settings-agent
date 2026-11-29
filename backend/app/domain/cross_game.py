"""Curated, catalogue-grounded cross-game analogies and verified 360° sensitivity helper.

Every relationship between VALORANT and Counter-Strike 2 controls is anchored to real setting IDs
in data/catalogs/*.json and explicitly classifies semantic equivalence vs. structural differences.
Validated hipfire and communication-key transfers can be staged for explicit review.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Literal, Optional

from ..catalog.loader import CatalogRegistry, coerce_number
from ..catalog.schema import DIMENSION_LABELS
from .observations import (
    FACT_SETTING_MAP, GAME_NAMES, STUDY_INSPECTION_KIND,
    detect_fact_discrepancies, setting_observations, study_inspections,
)
from .profile import ProfileService
from .store import Store
from .values import ValueError_, availability_problem, display_value, normalize_value, values_equal

RelationshipKind = Literal[
    "direct_equivalent",
    "similar_with_differences",
    "loose_analogy",
    "not_directly_comparable",
]

VAL_YAW = 0.07
CS2_YAW = 0.022
VAL_TO_CS2_RATIO = VAL_YAW / CS2_YAW

RELATIONSHIP_LABELS: dict[str, str] = {
    "direct_equivalent": "Direct functional equivalent",
    "similar_with_differences": "Similar function with differences",
    "loose_analogy": "Loose gameplay analogy",
    "not_directly_comparable": "Not directly comparable",
}


def parse_cross_game_direction(query: str, current_game: str) -> tuple[str, str, bool]:
    """Resolve explicit source and destination games from user text, defaulting to UI context only when ambiguous."""
    q = (query or "").lower()
    other = "valorant" if current_game == "cs2" else "cs2"
    has_val = bool(re.search(r"\bvalorant\b", q))
    q = re.sub(r"\bcounter[ -]?strike(?:\s*2)?\b", "cs2", q)
    has_cs2 = bool(re.search(r"\bcs2\b", q))

    if has_val and has_cs2:
        explicit_source = re.search(r"\bfrom\s+(valorant|cs2)\b", q)
        explicit_target = re.search(r"\b(?:to|into|for)\s+(valorant|cs2)\b", q)
        if explicit_source:
            src = explicit_source.group(1)
            return src, "cs2" if src == "valorant" else "valorant", True
        if explicit_target:
            dst = explicit_target.group(1)
            return "cs2" if dst == "valorant" else "valorant", dst, True
        if re.search(
            r"\b(?:valorant|my valorant)\b[^?.!]{0,50}\b(?:to|into|in|for|as)\b[^?.!]{0,30}\bcs2\b"
            r"|\bfrom\s+valorant\b"
            r"|\bcs2\b[^?.!]{0,40}\b(?:equivalent|counterpart|setting|key|version)\b[^?.!]{0,30}\bvalorant\b"
            r"|\bwhat\s+(?:in\s+)?cs2\b[^?.!]{0,40}\bvalorant\b",
            q,
        ):
            return "valorant", "cs2", True
        if re.search(
            r"\b(?:cs2|counter-?strike)\b[^?.!]{0,50}\b(?:to|into|in|for|as)\b[^?.!]{0,30}\bvalorant\b"
            r"|\bfrom\s+cs2\b"
            r"|\bvalorant\b[^?.!]{0,40}\b(?:equivalent|counterpart|setting|key|version)\b[^?.!]{0,30}\bcs2\b"
            r"|\bwhat\s+(?:in\s+)?valorant\b[^?.!]{0,40}\bcs2\b",
            q,
        ):
            return "cs2", "valorant", True

    if has_val and not has_cs2:
        if current_game == "valorant":
            if re.search(r"\b(?:equivalent|carry over|in the other game)\b", q):
                return "valorant", "cs2", False
            return "cs2", "valorant", False
        # Viewing CS2 and asking about VALORANT: distinguish "what was/is it in VALORANT" from "convert my setting to VALORANT"
        if re.search(r"\b(?:to|into)\s+valorant\b|\bequivalent\s+valorant\b", q):
            return "cs2", "valorant", True
        return "valorant", "cs2", True

    if has_cs2 and not has_val:
        if current_game == "cs2":
            if re.search(r"\b(?:to|into)\s+cs2\b|\bequivalent\s+cs2\b", q):
                return "valorant", "cs2", True
            return "valorant", "cs2", False
        if re.search(r"\b(?:to|into)\s+cs2\b|\bequivalent\s+cs2\b|\b(?:convert|transfer)\s+(?:my\s+)?cs2\b", q):
            if re.search(r"\b(?:to|into)\s+cs2\b|\bequivalent\s+cs2\b", q):
                return "valorant", "cs2", True
            return "cs2", "valorant", True
        return "cs2", "valorant", True

    return other, current_game, False

CROSS_GAME_MAPPINGS: list[dict[str, Any]] = [
    {
        "id": "push_to_talk",
        "topic": "Team Voice & Push-to-Talk",
        "relationship": "similar_with_differences",
        "keywords": [
            "push to talk", "push-to-talk", "ptt", "mic", "microphone", "voice chat",
            "voice", "comms", "communication key", "same key", "talk", "voice button", "mic key", "talk key",
        ],
        "valorantIds": [
            "val.controls.key_team_ptt",
            "val.controls.key_party_ptt",
            "val.audio.party_voice_activation",
        ],
        "cs2Ids": [
            "cs2.kbmouse.key_mic",
            "cs2.audio.voice_mode",
            "cs2.audio.streamlined_ptt",
        ],
        "personalFactKeys": ["push_to_talk_key", "voice_activation"],
        "summary": (
            "VALORANT separates Team Push-to-Talk and Party Push-to-Talk (with optional Automatic party voice), "
            "whereas CS2 uses a single Use Microphone key combined with Voice/Microphone Mode (Push to Use Mic vs Open Mic)."
        ),
        "differences": (
            "In CS2, if you use Push-to-Talk in external apps or saw audio hitches on key press, Steam also exposes "
            "Streamlined Push To Talk; unlike VALORANT, CS2 does not split Team vs Party voice bindings."
        ),
        "safetyNote": "A grounded team-voice transfer can be reviewed. Choose a free key before applying.",
        "proposable": False,
    },
    {
        "id": "mouse_sensitivity",
        "topic": "Hipfire Mouse Sensitivity (360° Distance)",
        "relationship": "similar_with_differences",
        "keywords": [
            "sensitivity", "sens", "aim", "dpi", "edpi", "360", "mouse", "cm/360",
            "scoped", "zoom", "ads", "mouse speed", "turn speed", "convert sensitivity", "convert",
        ],
        "valorantIds": [
            "val.general.sensitivity_aim",
            "val.general.scoped_sensitivity",
        ],
        "cs2Ids": [
            "cs2.kbmouse.mouse_sensitivity",
            "cs2.kbmouse.zoom_sensitivity",
        ],
        "personalFactKeys": ["mouse_sensitivity"],
        "summary": (
            "Both games expose raw yaw-based hipfire sensitivity sliders. Under default yaw scaling "
            "(VALORANT 0.07 deg/count vs CS2 m_yaw 0.022 deg/count), multiplying VALORANT hipfire sensitivity by "
            "0.07 / 0.022 (≈ 3.1818) matches physical mouse distance for a 360° turn."
        ),
        "differences": (
            "Physical 360° match does NOT mean identical visual feel: default 16:9 horizontal FOV differs "
            "(103° in VALORANT vs ~106.26° in CS2), and weapon ADS vs CS2 AWP/Scout zoom multipliers scale differently."
        ),
        "safetyNote": "A grounded hipfire conversion can be staged for review. Apply explicitly after checking DPI and aim feel.",
        "proposable": False,
    },
    {
        "id": "utilities_and_abilities",
        "topic": "Abilities (VALORANT) vs. Grenades & Utility (CS2)",
        "relationship": "loose_analogy",
        "keywords": [
            "ability", "abilities", "grenade", "grenades", "utility", "flash", "flashbang",
            "smoke", "molotov", "molly", "incendiary", "he", "ultimate", "signature", "nade",
        ],
        "valorantIds": [
            "val.controls.key_ability_1",
            "val.controls.key_ability_2",
            "val.controls.key_ability_3",
            "val.controls.key_ultimate",
        ],
        "cs2Ids": [
            "cs2.kbmouse.key_flashbang",
            "cs2.kbmouse.key_smoke",
            "cs2.kbmouse.key_he_grenade",
            "cs2.kbmouse.key_molotov",
        ],
        "personalFactKeys": ["utility_key_habit"],
        "summary": (
            "VALORANT maps 3 agent abilities plus an Ultimate onto Q/E/C/X, while CS2 separates individual "
            "purchasable grenade slots (Flashbang, Smoke Grenade, HE Grenade, Molotov / Incendiary)."
        ),
        "differences": (
            "Mechanics and counts do not align 1:1 (every CS2 player can hold multiple grenade classes, and there is no "
            "agent Ultimate slot). Also note CS2 default F is Inspect Weapon while E is Use; in VALORANT F is Use Object."
        ),
        "safetyNote": "Do not blindly copy keybinds across games — map only the grenade binds whose ergonomics match your hand comfort.",
        "proposable": False,
    },
    {
        "id": "movement_and_use_keys",
        "topic": "Walk, Crouch, Drop, Ping & Use Keys",
        "relationship": "similar_with_differences",
        "keywords": [
            "walk", "crouch", "duck", "jump", "ping", "use", "inspect", "drop", "reload",
            "interact", "defuse", "plant", "keybind", "keybinds", "controls", "binds",
        ],
        "valorantIds": [
            "val.controls.key_walk",
            "val.controls.key_crouch",
            "val.controls.key_use_object",
            "val.controls.key_jump",
            "val.controls.key_ping",
            "val.controls.key_reload",
            "val.controls.key_drop",
            "val.controls.key_inspect",
        ],
        "cs2Ids": [
            "cs2.kbmouse.key_walk",
            "cs2.kbmouse.key_duck",
            "cs2.kbmouse.key_use",
            "cs2.kbmouse.key_jump",
            "cs2.kbmouse.key_player_ping",
            "cs2.kbmouse.key_reload",
            "cs2.kbmouse.key_drop",
            "cs2.kbmouse.key_inspect",
        ],
        "personalFactKeys": ["ping_key", "crouch_walk_convention"],
        "summary": (
            "Core WASD/Walk/Drop keys mirror cleanly across games, while Use and Inspect swap defaults: "
            "VALORANT uses F for Use Object and Y for Inspect, whereas CS2 defaults E to Use and F to Inspect Weapon."
        ),
        "differences": (
            "Also check Duck Mode / Walk Mode (Hold vs Toggle) in CS2 Keyboard & Mouse Settings if you rely on hold-to-walk "
            "precision, and rebind Player Ping intentionally if you are accustomed to Z in VALORANT (CS2 defaults MOUSE3)."
        ),
        "safetyNote": (
            "A key you rebound in the source game can be staged for review. Conflicts with existing bindings must be "
            "resolved before applying, and keys you left at their defaults are never treated as a preference."
        ),
        "proposable": False,
    },
    {
        "id": "crosshair_traits",
        "topic": "Crosshair Characteristics",
        "relationship": "similar_with_differences",
        "keywords": [
            "crosshair", "reticle", "dot", "outline", "outlines", "center dot",
            "static", "gap", "thickness", "color",
        ],
        "valorantIds": [
            "val.crosshair.primary_color",
            "val.crosshair.primary_outlines",
            "val.crosshair.primary_center_dot",
            "val.crosshair.primary_inner_length",
            "val.crosshair.primary_inner_thickness",
        ],
        "cs2Ids": [
            "cs2.crosshair.xhair_color_hex",
            "cs2.crosshair.xhair_style",
            "cs2.crosshair.xhair_outline",
            "cs2.crosshair.xhair_center_dot",
            "cs2.crosshair.xhair_length",
            "cs2.crosshair.xhair_thickness",
        ],
        "personalFactKeys": ["crosshair_style"],
        "summary": (
            "Both games support static vs. dynamic behavior, outlines, center dot, color, thickness, and line length, "
            "letting you match overall visual traits (e.g., high-contrast cyan static crosshair with outlines)."
        ),
        "differences": (
            "Crosshair units, resolutions, and spread/recoil rendering differ between engines, so numerical length/thickness "
            "and share codes cannot be converted into a pixel-identical reticle."
        ),
        "safetyNote": (
            "A crosshair color you changed in the source game, when it is a color both games share, can be staged for review. "
            "Style, length and thickness stay manual: preview them in each game's crosshair controls."
        ),
        "proposable": False,
    },
    {
        "id": "frame_pacing_latency",
        "topic": "V-Sync, NVIDIA Reflex & Display Mode",
        "relationship": "direct_equivalent",
        "keywords": [
            "vsync", "v-sync", "reflex", "nvidia reflex", "input latency", "input lag",
            "display mode", "fullscreen", "frame pacing", "tearing", "fps", "latency",
        ],
        "valorantIds": [
            "val.video.vsync",
            "val.video.nvidia_reflex",
            "val.video.display_mode",
        ],
        "cs2Ids": [
            "cs2.video.vsync",
            "cs2.video.nvidia_reflex",
            "cs2.video.display_mode",
        ],
        "personalFactKeys": [],
        "summary": (
            "Exclusive Fullscreen, V-Sync Off, and NVIDIA Reflex (Enabled / Enabled + Boost) play the same role in both "
            "titles when prioritizing low display/render input latency."
        ),
        "differences": (
            "CS2 queues Video changes behind an explicit Apply Changes step inside Advanced Video, while VALORANT saves Video options immediately."
        ),
        "safetyNote": "Only applicable when your priorities support low latency or performance (requires NVIDIA GPU for Reflex).",
        "proposable": True,
    },
    {
        "id": "player_visibility_clarity",
        "topic": "Enemy Visibility & Contrast Controls",
        "relationship": "similar_with_differences",
        "keywords": [
            "visibility", "clarity", "contrast", "boost player contrast", "enemy highlight",
            "vignette", "bloom", "see enemies", "spot enemies",
        ],
        "valorantIds": [
            "val.general.enemy_highlight_color",
            "val.video.vignette",
            "val.video.bloom",
            "val.video.improve_clarity",
        ],
        "cs2Ids": [
            "cs2.video.boost_player_contrast",
            "cs2.game.player_colors",
        ],
        "personalFactKeys": [],
        "summary": (
            "VALORANT relies on Enemy Highlight Color plus turning off distracting post-processing (Vignette, Bloom), "
            "while CS2 highlights silhouettes at range primarily via Boost Player Contrast."
        ),
        "differences": (
            "CS2's Show Player Colors in Competitive colors teammates on the radar rather than rendering enemy outlines."
        ),
        "safetyNote": "Abstract visibility priority transfers cleanly across games without assuming identical post-processing controls.",
        "proposable": True,
    },
    {
        "id": "positional_audio",
        "topic": "Positional Audio & Footstep Cues",
        "relationship": "similar_with_differences",
        "keywords": [
            "audio", "hrtf", "footsteps", "eq", "perspective", "headphone", "positional", "sound",
        ],
        "valorantIds": [
            "val.audio.enable_hrtf",
            "val.audio.speaker_configuration",
            "val.audio.voip_ducks_music",
        ],
        "cs2Ids": [
            "cs2.audio.eq_profile",
            "cs2.audio.perspective_correction",
            "cs2.audio.mute_mvp_music",
        ],
        "personalFactKeys": [],
        "summary": (
            "VALORANT offers an Enable HRTF toggle. In CS2, Perspective Correction changes how you hear sound direction. "
            "EQ profiles change frequency balance."
        ),
        "differences": (
            "CS2 provides headphone EQ profiles (Natural / Crisp / Smooth) directly in audio settings rather than a single HRTF toggle."
        ),
        "safetyNote": "Different audio engines — test both in practice matches with headphones.",
        "proposable": True,
    },
]


def validate_cross_game_mappings(registry: CatalogRegistry) -> list[str]:
    """Return any catalog ID errors across CROSS_GAME_MAPPINGS (empty when valid)."""
    errors: list[str] = []
    for m in CROSS_GAME_MAPPINGS:
        for sid in m["valorantIds"]:
            if registry.setting("valorant", sid) is None:
                errors.append(f"{m['id']}: unknown valorant settingId '{sid}'")
        for sid in m["cs2Ids"]:
            if registry.setting("cs2", sid) is None:
                errors.append(f"{m['id']}: unknown cs2 settingId '{sid}'")
    for transfer in TRANSFERS:
        for game, sid in (("valorant", transfer.val), ("cs2", transfer.cs2)):
            if registry.setting(game, sid) is None:
                errors.append(f"{transfer.topic}: unknown {game} settingId '{sid}'")
    return errors


def convert_hipfire_sensitivity(
    source_game: str,
    target_game: str,
    source_value: Any,
    *,
    confirmed: bool = True,
) -> dict[str, Any]:
    """Convert hipfire sensitivity along a verified 360-degree yaw ratio with explicit caveats."""
    num = coerce_number(source_value)
    if num is None or num <= 0:
        return {
            "convertible": False,
            "sourceGame": source_game,
            "targetGame": target_game,
            "reason": "Need a positive source hipfire sensitivity number (plus matching mouse DPI) before calculating a 360° starting point.",
            "assumptions": [
                "Mouse DPI stays identical across both games.",
                "CS2 m_yaw remains at its default 0.022 and OS pointer acceleration is off.",
            ],
            "caveats": [
                "Even with matching physical 360° distance, perceived aim feel differs slightly because 16:9 FOV differs (VALORANT 103° vs CS2 ~106.26°) and scoped multipliers scale differently.",
            ],
        }
    if source_game == "valorant" and target_game == "cs2":
        if not (0.01 <= num <= 10.0):
            return {
                "convertible": False,
                "sourceGame": source_game,
                "targetGame": target_game,
                "reason": f"VALORANT sensitivity {num:g} is outside the simulator’s 0.01–10.0 range; please double-check your source value first.",
                "assumptions": [],
                "caveats": [],
            }
        converted = round(num * VAL_TO_CS2_RATIO, 2)
        formula = f"{num:g} × (0.07 / 0.022) ≈ {converted:.2f}"
    elif source_game == "cs2" and target_game == "valorant":
        if not (0.1 <= num <= 8.0):
            return {
                "convertible": False,
                "sourceGame": source_game,
                "targetGame": target_game,
                "reason": f"CS2 sensitivity {num:g} is outside the expected 0.1–8.0 range; please double-check your source value first.",
                "assumptions": [],
                "caveats": [],
            }
        converted = round(num / VAL_TO_CS2_RATIO, 3)
        formula = f"{num:g} × (0.022 / 0.07) ≈ {converted:.3f}"
    else:
        return {
            "convertible": False,
            "sourceGame": source_game,
            "targetGame": target_game,
            "reason": "Choose distinct source and target games (VALORANT ↔ CS2).",
            "assumptions": [],
            "caveats": [],
        }

    return {
        "convertible": True,
        "confirmed": confirmed,
        "sourceGame": source_game,
        "targetGame": target_game,
        "sourceValue": round(num, 3),
        "convertedValue": converted,
        "formula": formula,
        "assumptions": [
            "Assumes identical mouse DPI/polling rate between games.",
            "Assumes CS2 default m_yaw = 0.022 and Raw Input / no OS mouse acceleration.",
        ],
        "caveats": [
            "Matches physical 360° hipfire turn distance — NOT identical screen-space speed because horizontal FOV differs (VALORANT 103° vs CS2 ~106.26° at 16:9).",
            "ADS / scoped sniper multipliers are separate and cannot be copied 1:1 with this ratio.",
        ],
    }


def _setting_snapshot(store: Store, vals: dict[str, Any], game: str, setting_id: str) -> Optional[dict[str, Any]]:
    s = store.registry.setting(game, setting_id)
    if s is None:
        return None
    cur = vals.get(setting_id)
    return {
        "settingId": s.id,
        "game": game,
        "label": s.exactLabel,
        "path": s.canonicalPath,
        "controlType": s.controlType,
        "aiProposable": s.aiProposable,
        "currentValue": cur,
        "currentDisplay": display_value(s, cur),
    }


def compare_cross_game(
    store: Store,
    profile: ProfileService,
    conn: sqlite3.Connection,
    *,
    query: str,
    current_game: str,
    source_sensitivity: Optional[float] = None,
    source_game: Optional[str] = None,
    target_game: Optional[str] = None,
) -> dict[str, Any]:
    """Find grounded cross-game analogies in an explicit direction using live observed settings."""
    q = (query or "").lower()
    if source_game in ("valorant", "cs2") and target_game in ("valorant", "cs2") and source_game != target_game:
        src_game, tgt_game, explicit_dir = source_game, target_game, True
    else:
        src_game, tgt_game, explicit_dir = parse_cross_game_direction(query, current_game)

    evidence = cross_game_evidence(store, profile, conn, src_game, tgt_game)
    opportunities = cross_game_opportunities(store, profile, conn, evidence)
    personalized = is_personalized_transfer_query(query, current_game)
    specific_topics = set()
    for mapping in CROSS_GAME_MAPPINGS:
        for kw in mapping["keywords"]:
            if kw in {"use", "inspect", "convert", "controls", "same key", "mouse", "color", "he", "talk"}:
                continue
            if re.search(rf"\b{re.escape(kw)}\b", q):
                specific_topics.add(mapping["id"])
    for topic, names in {
        "anti_aliasing": r"anti.alias|msaa",
        "texture_quality": r"texture|graphics|video",
        "material_quality": r"material|shader|graphics|video",
        "texture_filtering": r"anisotropic|texture filtering|graphics|video",
        "volume": r"volume|loudness|music",
        "shadows": r"shadow",
        "radar": r"minimap|radar",
    }.items():
        if re.search(names, q):
            specific_topics.add(topic)
    if re.search(r"\b(?:graphics|video)\b", q):
        specific_topics.update({"frame_pacing_latency", "anti_aliasing", "visual_clarity"})
    if re.search(r"\b(?:audio|sound)\b", q):
        specific_topics.add("volume")
    relevant = [o for o in opportunities if not specific_topics or o["topic"] in specific_topics]
    transfer_fields = {
        "personalized": personalized,
        "broadTransfer": personalized and not specific_topics,
        "opportunities": relevant,
        "observedSourceSettings": [o for o in evidence["sourceSettings"].values() if o["sourceKind"] != "default"],
        "weakInspections": evidence["weakInspections"],
    }

    val_vals = store.flat_values(conn, "valorant")
    cs2_vals = store.flat_values(conn, "cs2")
    facts = profile.personal_facts(conn)
    facts_by_key = {(f["factKey"], f.get("originGame")): f for f in facts}
    discrepancies = {
        (d["factKey"], d["game"]): d
        for d in detect_fact_discrepancies(store, profile, conn)
    }
    prefs = [p for p in profile.applicable_preferences(conn, tgt_game) if p["scope"] == "durable"]

    scored: list[tuple[int, dict[str, Any]]] = []
    broad_transfer = any(
        k in q for k in (
            "carry over", "what should i change based on", "move my settings", "new to cs2",
            "new to valorant", "similarities", "setup carry", "from valorant to cs2",
            "from cs2 to valorant", "equivalent", "switch from",
        )
    )
    for m in CROSS_GAME_MAPPINGS:
        hits = 0
        for kw in m["keywords"]:
            if " " in kw:
                if kw in q:
                    hits += 2
            elif re.search(rf"\b{re.escape(kw)}\b", q):
                hits += 1
        if hits > 0 or (broad_transfer and m["id"] in ("push_to_talk", "mouse_sensitivity", "frame_pacing_latency")):
            scored.append((max(1, hits), m))
    scored.sort(key=lambda t: -t[0])

    if not scored:
        return {
            **transfer_fields,
            "matched": bool(relevant and personalized),
            "currentGame": current_game,
            "sourceGame": src_game,
            "targetGame": tgt_game,
            "otherGame": src_game if tgt_game == current_game else tgt_game,
            "directionExplicit": explicit_dir,
            "comparisons": [],
            "durablePriorities": [
                {"dimension": p["dimension"], "label": DIMENSION_LABELS.get(p["dimension"], p["dimension"]), "originGame": p.get("originGame")}
                for p in prefs
            ],
            "note": (
                f"Found {len(relevant)} source-grounded comparisons." if relevant and personalized else
                "No direct curated analogy matched that request across VALORANT and CS2. "
                "Ask about push-to-talk, mouse sensitivity, abilities vs. grenades, movement/use keys, crosshairs, or V-Sync/Reflex/contrast/audio."
            ),
        }

    src_name = "VALORANT" if src_game == "valorant" else "CS2"
    tgt_name = "VALORANT" if tgt_game == "valorant" else "CS2"
    comparisons: list[dict[str, Any]] = []
    for _, m in scored[:3]:
        val_settings = [x for sid in m["valorantIds"] if (x := _setting_snapshot(store, val_vals, "valorant", sid))]
        cs2_settings = [x for sid in m["cs2Ids"] if (x := _setting_snapshot(store, cs2_vals, "cs2", sid))]
        src_settings = val_settings if src_game == "valorant" else cs2_settings
        tgt_settings = cs2_settings if tgt_game == "cs2" else val_settings

        matching_facts = []
        comp_discrepancies = []
        for fk in m.get("personalFactKeys", []):
            f = facts_by_key.get((fk, src_game)) or facts_by_key.get((fk, tgt_game)) or facts_by_key.get((fk, None))
            if f:
                matching_facts.append(f)
            disc = discrepancies.get((fk, src_game)) or discrepancies.get((fk, tgt_game))
            if disc:
                comp_discrepancies.append(disc)

        discrepancy_note = " ".join(d["explanation"] for d in comp_discrepancies) if comp_discrepancies else None
        primary_src_obs = evidence["sourceSettings"].get(src_settings[0]["settingId"]) if src_settings else None

        item: dict[str, Any] = {
            "id": m["id"],
            "topic": m["topic"],
            "relationship": m["relationship"],
            "relationshipLabel": RELATIONSHIP_LABELS[m["relationship"]],
            "sourceGame": src_game,
            "targetGame": tgt_game,
            "directionExplicit": explicit_dir,
            "summary": m["summary"],
            "differences": m["differences"],
            "safetyNote": m["safetyNote"],
            "proposable": m["proposable"] or any(o["topic"] == m["id"] and o["canStage"] for o in relevant),
            "valorantSettings": val_settings,
            "cs2Settings": cs2_settings,
            "confirmedFacts": matching_facts,
            "discrepancyNote": discrepancy_note,
            "sourceEvidence": primary_src_obs["sourceKind"] if primary_src_obs else None,
            "sourceEvidenceLabel": primary_src_obs["sourceLabel"] if primary_src_obs else None,
            "targetNavigateGame": tgt_game,
            "targetNavigateId": tgt_settings[0]["settingId"] if tgt_settings else None,
        }

        if m["id"] == "mouse_sensitivity":
            sens_fact = facts_by_key.get(("mouse_sensitivity", src_game))
            sens_disc = discrepancies.get(("mouse_sensitivity", src_game))
            if source_sensitivity is not None:
                conv = convert_hipfire_sensitivity(src_game, tgt_game, source_sensitivity, confirmed=True)
                conv["sourceOrigin"] = "user_message"
                conv["sourceNote"] = f"Calculated from the {src_name} sensitivity ({source_sensitivity:g}) in your message."
            elif primary_src_obs and primary_src_obs["value"] is not None:
                live_val = primary_src_obs["value"]
                is_deliberate = bool(primary_src_obs["deliberate"])
                conv = convert_hipfire_sensitivity(
                    src_game, tgt_game, live_val, confirmed=is_deliberate or bool(sens_fact and not sens_disc)
                )
                conv["sourceOrigin"] = primary_src_obs["sourceKind"]
                if sens_disc:
                    conv["sourceNote"] = (
                        f"Your saved profile note says {sens_fact['valueText']}, while your current {src_name} setting is "
                        f"{primary_src_obs['display']} ({primary_src_obs['sourceLabel'].lower()}). Calculation uses current {primary_src_obs['display']}."
                    )
                elif sens_fact:
                    conv["sourceNote"] = f"Uses your confirmed & current {src_name} sensitivity ({primary_src_obs['display']})."
                elif is_deliberate:
                    conv["sourceNote"] = f"Observed from the {src_name} sensitivity you set ({primary_src_obs['display']})."
                else:
                    conv["sourceNote"] = (
                        f"Observed from current {src_name} configuration ({primary_src_obs['display']}; "
                        f"{primary_src_obs['sourceLabel'].lower()}, not asserted as a lasting personal habit)."
                    )
            elif sens_fact:
                conv = convert_hipfire_sensitivity(src_game, tgt_game, sens_fact["valueText"], confirmed=True)
                conv["sourceOrigin"] = "confirmed_fact"
                conv["sourceNote"] = f"Calculated from your saved {src_name} preference ({sens_fact['valueText']})."
            else:
                conv = convert_hipfire_sensitivity(src_game, tgt_game, None, confirmed=False)
                conv["sourceOrigin"] = "missing"
                conv["sourceNote"] = f"No current or confirmed sensitivity found for {src_name}."

            if tgt_settings:
                setting = store.require_setting(tgt_game, tgt_settings[0]["settingId"])
                if conv["convertible"]:
                    try:
                        normalize_value(setting, conv["convertedValue"], strict=True)
                    except ValueError_:
                        conv.update(convertible=False, reason=(
                            f"The computed match ({conv['convertedValue']:g}) is outside the valid {tgt_name} slider values."
                        ))
                conv["currentTargetDisplay"] = tgt_settings[0]["currentDisplay"]
                conv["targetSettingLabel"] = tgt_settings[0]["label"]
            item["sensitivityConversion"] = conv
        elif discrepancy_note:
            item["summary"] = f"{m['summary']} {discrepancy_note}"

        comparisons.append(item)

    return {
        **transfer_fields,
        "matched": True,
        "currentGame": current_game,
        "sourceGame": src_game,
        "targetGame": tgt_game,
        "otherGame": src_game if tgt_game == current_game else tgt_game,
        "directionExplicit": explicit_dir,
        "comparisons": comparisons,
        "durablePriorities": [
            {"dimension": p["dimension"], "label": DIMENSION_LABELS.get(p["dimension"], p["dimension"]), "originGame": p.get("originGame")}
            for p in prefs
        ],
    }


def cross_game_evidence(store: Store, profile: ProfileService, conn: sqlite3.Connection,
                        source_game: str, target_game: str) -> dict[str, Any]:
    """Read the actual workspaces with separate provenance for settings and confirmed memory."""
    observed = setting_observations(store, conn, source_game)
    supporting: dict[str, list[str]] = {}
    contrary = set()
    for sid, row in observed.items():
        if row["sourceKind"] != "user_manual":
            continue
        for hint in store.require_setting(source_game, sid).goalHints:
            before = any(values_equal(row["initialValue"], v) for v in hint.prefer)
            after = any(values_equal(row["value"], v) for v in hint.prefer)
            if after and not before:
                supporting.setdefault(hint.dimension, []).append(sid)
            elif before and not after:
                contrary.add(hint.dimension)
    return {
        "sourceGame": source_game,
        "targetGame": target_game,
        "sourceSettings": observed,
        "tentativePatterns": [
            {"dimension": dimension, "settingIds": ids}
            for dimension, ids in supporting.items() if len(ids) >= 2 and dimension not in contrary
        ],
        "targetSettings": setting_observations(store, conn, target_game),
        "confirmedFacts": [f for f in profile.personal_facts(conn)
                           if f.get("originGame") == source_game and f["source"] != "seed"],
        "confirmedPriorities": [p for p in profile.applicable_preferences(conn, target_game)
                                if p["scope"] == "durable" and p["source"] != "seed"],
        "weakInspections": study_inspections(store, conn, source_game) + [
            {"settingId": row["setting_id"], "observedAt": row["created_at"], "strength": "weak",
             "sourceKind": "discover_inspection", "sourceLabel": "Checked in Discover"}
            for row in conn.execute(
                "SELECT setting_id,created_at FROM evidence WHERE game=? AND kind='discover_inspection' "
                "ORDER BY rowid DESC LIMIT 12", (source_game,)
            )
        ],
    }


# Only colors both games render identically by name are matched; pink, yellow-green and custom stay inspect-only.
CROSSHAIR_COLORS = {"white": "#FFFFFF", "green": "#00FF00", "yellow": "#FFFF00", "cyan": "#00FFFF", "red": "#FF0000"}


TRANSFER_ASSUMPTIONS = {
    "sensitivity": "the same mouse DPI and default yaw in both games",
    "key": "the same key is comfortable in the other game's layout",
    "color": "the same named color stays easy to see on the other game's maps",
    "volume": "equal slider percentages sound about equally loud",
}


@dataclass(frozen=True)
class Transfer:
    topic: str
    val: str
    cs2: str
    dimension: str
    score: float
    caveat: str
    val_to_cs2: Optional[dict[str, str]] = None
    kind: str = "inspect"


TRANSFERS = (
    Transfer("mouse_sensitivity", "val.general.sensitivity_aim", "cs2.kbmouse.mouse_sensitivity",
             "comfort", 3.2, "a 360° hipfire match assumes identical DPI and can feel different because FOV and ADS differ",
             kind="sensitivity"),
    Transfer("push_to_talk", "val.controls.key_team_ptt", "cs2.kbmouse.key_mic", "communication", 2.5,
             "CS2 uses the voice key in Push To Talk mode",
             kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_ping", "cs2.kbmouse.key_player_ping", "communication", 2.4,
             "key availability depends on the rest of your layout", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_crouch", "cs2.kbmouse.key_duck", "comfort", 2.5,
             "CS2 Duck can be Hold or Toggle (Duck Mode), and the key may already be used by another CS2 control", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_jump", "cs2.kbmouse.key_jump", "comfort", 2.3,
             "the key may already be used by another CS2 control", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_walk", "cs2.kbmouse.key_walk", "comfort", 2.3,
             "CS2 Walk can be Hold or Toggle (Walk Mode), and the key may already be used by another CS2 control", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_use_object", "cs2.kbmouse.key_use", "comfort", 2.2,
             "CS2 puts Inspect Weapon and the Buy Menu on nearby keys, so check for conflicts", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_reload", "cs2.kbmouse.key_reload", "comfort", 2.2,
             "the key may already be used by another CS2 control", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_drop", "cs2.kbmouse.key_drop", "comfort", 2.0,
             "the key may already be used by another CS2 control", kind="key"),
    Transfer("movement_and_use_keys", "val.controls.key_inspect", "cs2.kbmouse.key_inspect", "comfort", 2.0,
             "the key may already be used by another CS2 control", kind="key"),
    Transfer("frame_pacing_latency", "val.video.vsync", "cs2.video.vsync", "input_latency", 3.4,
             "disabling synchronization can reduce waiting but allow tearing",
             {"off": "0", "on": "1"}),
    Transfer("anti_aliasing", "val.video.anti_aliasing", "cs2.video.msaa", "visibility", 3.1,
             "higher sample counts can smooth edges at a rendering cost",
             {"none": "0", "msaa_2x": "2", "msaa_4x": "4"}),
    Transfer("texture_quality", "val.video.texture_quality", "cs2.video.model_texture_detail", "visual_quality", 3.0,
             "the CS2 control also affects model detail",
             {"low": "0", "med": "1", "high": "2"}),
    Transfer("material_quality", "val.video.material_quality", "cs2.video.shader_detail", "performance", 2.9,
             "the engines render surface effects differently",
             {"low": "0", "high": "1"}),
    Transfer("positional_audio", "val.audio.enable_hrtf", "cs2.audio.perspective_correction", "audio_awareness", 2.6,
             "the games process directional sound differently"),
    Transfer("texture_filtering", "val.video.anisotropic_filtering", "cs2.video.texture_filtering", "visual_quality", 2.8,
             "sharper angled textures can cost rendering time",
             {"2x": "2", "4x": "3", "8x": "4", "16x": "5"}),
    Transfer("visual_clarity", "val.general.enemy_highlight_color", "cs2.video.boost_player_contrast", "visibility", 2.2,
             "player contrast changes silhouette separation without copying outline colors"),
    Transfer("visual_clarity", "val.video.bloom", "cs2.video.boost_player_contrast", "visibility", 1.9,
             "bloom controls glow while player contrast changes silhouette separation"),
    Transfer("crosshair_traits", "val.crosshair.primary_color", "cs2.crosshair.xhair_color_hex", "visibility", 2.5,
             "color contrast varies by map and by game, and only the shared named colors are matched",
             CROSSHAIR_COLORS, kind="color"),
    Transfer("crosshair_traits", "val.crosshair.primary_center_dot", "cs2.crosshair.xhair_center_dot", "visibility", 2.2,
             "a center dot is drawn differently in each game", {"off": "0", "on": "1"}),
    Transfer("crosshair_traits", "val.crosshair.primary_outlines", "cs2.crosshair.xhair_outline", "visibility", 2.1,
             "CS2 also offers a half outline, which is not copied", {"off": "0", "on": "1"}),
    Transfer("volume", "val.audio.overall_volume", "cs2.audio.master_volume", "comfort", 2.6,
             "loudness also depends on each game's mix and your system volume", kind="volume"),
    Transfer("volume", "val.audio.music_overall_volume", "cs2.audio.master_music_volume", "focus", 2.3,
             "CS2 also sets music per moment (menu, round start, round end), and this only matches the overall level",
             kind="volume"),
    Transfer("shadows", "val.video.cast_shadows", "cs2.video.global_shadow_quality", "performance", 2.2,
             "the games expose shadows differently, so compare the quality tiers before changing anything"),
    Transfer("radar", "val.general.minimap_zoom", "cs2.game.radar_map_zoom", "visibility", 2.0,
             "the maps and zoom scales differ"),
)

PERSONAL_TRANSFER_IDS = {sid for r in TRANSFERS if r.kind != "inspect" for sid in (r.val, r.cs2)}
KEY_ALIASES = {
    "Left Mouse Button": "MOUSE1", "Right Mouse Button": "MOUSE2", "Middle Mouse Button": "MOUSE3",
    "Thumb Mouse Button": "MOUSE4", "Thumb Mouse Button 2": "MOUSE5", "Mouse Wheel Up": "MWHEELUP",
    "Mouse Wheel Down": "MWHEELDOWN", "Left Shift": "SHIFT", "Right Shift": "RSHIFT",
    "Left Ctrl": "CTRL", "Right Ctrl": "RCTRL", "Left Alt": "ALT", "Right Alt": "RALT",
    "Space Bar": "SPACE", "Caps Lock": "CAPSLOCK", "Page Up": "PGUP", "Page Down": "PGDN",
    "Insert": "INS", "Delete": "DEL", "Up": "UPARROW", "Down": "DOWNARROW",
    "Left": "LEFTARROW", "Right": "RIGHTARROW", "Tab": "TAB", "Escape": "ESCAPE",
    "Enter": "ENTER", "Backspace": "BACKSPACE", "Home": "HOME", "End": "END",
    **{f"Num {i}": f"KP_{i}" for i in range(10)},
}


def transfer_source_problem(store: Store, conn: sqlite3.Connection, source: dict[str, Any]) -> Optional[str]:
    obs = setting_observations(store, conn, source["game"], source["settingId"]).get(source["settingId"])
    if (not obs or obs["revision"] != source["revision"] or obs["sourceKind"] != source["sourceKind"]
            or not values_equal(obs["value"], source["value"])):
        return f"The source {source['label']} changed. Refresh the transfer before applying."
    fact_id = source.get("confirmedFactId")
    if fact_id and not conn.execute("SELECT 1 FROM personal_setup_facts WHERE id=? AND active=1", (fact_id,)).fetchone():
        return "The saved setup fact was removed. Refresh the transfer before applying."
    return None


def keybind_problem(store: Store, game: str, setting_id: str, value: Any, values: dict[str, Any]) -> Optional[str]:
    if not value:
        return "Choose a key to keep this control bound."
    conflicts = [s.exactLabel for s in store.registry.settings(game)
                 if s.controlType == "keybind" and s.id != setting_id and values_equal(values.get(s.id), value)]
    if conflicts:
        return f"{value} is already bound to {', '.join(conflicts)}. Choose a free key or resolve the binding in Settings."
    if setting_id == "cs2.kbmouse.key_mic" and values.get("cs2.audio.voice_mode") != "1":
        return "Voice/Microphone Mode must be Push To Talk for this transfer. Review it in Audio."
    return None


def cross_game_opportunities(
    store: Store, profile: ProfileService, conn: sqlite3.Connection, evidence: dict[str, Any]
) -> list[dict[str, Any]]:
    source, target = evidence["sourceGame"], evidence["targetGame"]
    source_name, target_name = GAME_NAMES[source], GAME_NAMES[target]
    targets = evidence["targetSettings"]
    flat = {sid: row["value"] for sid, row in targets.items()}
    locks = set(store.locks(conn, target))
    protected = profile.objective_protections(conn, target)
    hw = store.hardware(conn)
    prefs = evidence["confirmedPriorities"]
    facts = {FACT_SETTING_MAP.get(f["factKey"], {}).get(source): f for f in evidence["confirmedFacts"]}
    inspections = {i["settingId"]: i for i in evidence["weakInspections"] if i["sourceKind"] == STUDY_INSPECTION_KIND}
    tentative = {p["dimension"] for p in evidence["tentativePatterns"]}
    result = []
    for rule in TRANSFERS:
        src_id, tgt_id = (rule.val, rule.cs2) if source == "valorant" else (rule.cs2, rule.val)
        obs, tgt = evidence["sourceSettings"].get(src_id), targets.get(tgt_id)
        if not obs or not tgt:
            continue
        fact = facts.get(src_id)
        if fact:
            source_setting = store.require_setting(source, src_id)
            try:
                fact_value = normalize_value(source_setting, fact["valueText"], strict=True)
            except ValueError_:
                fact_value = None
            if fact_value is None or not values_equal(obs["value"], fact_value):
                fact = None
        inspection = inspections.get(src_id)
        if not obs["deliberate"] and not fact and not inspection:
            continue
        setting = store.require_setting(target, tgt_id)
        if availability_problem(store.registry, setting, flat, hw):
            continue
        source_label = f"{source_name} {obs['label']}"
        target_label = f"{target_name} {setting.exactLabel}"
        if inspection and not obs["deliberate"] and not fact:
            based_on = f"You inspected {source_label} without a lasting change."
            why = f"Your inspection suggests {target_label} is worth comparing because {rule.caveat}."
            # Reward up to three clicks while keeping even the strongest inspection below a manual edit.
            score = 1.30 + 0.20 * (rule.score - 1.9) + 0.10 * (min(inspection["count"], 3) - 1)
            result.append({
                "topic": rule.topic, "settingId": tgt_id, "target": tgt, "source": obs,
                "targetValue": None, "targetDisplay": None, "dimension": rule.dimension,
                "basedOn": based_on, "why": why,
                "discoverWhy": f"You inspected {source_label} without a lasting change, so check {target_label} to see how {rule.caveat}.",
                "tradeoff": setting.riskOrTradeoffs, "uncertainty": "Inspection suggests interest or uncertainty.",
                "inspectionEvidence": inspection, "score": round(score, 3),
                "canStage": False, "collisionReason": None, "aligned": False,
            })
            continue
        current, original = tgt["value"], obs["value"]
        value, caveats, problem = None, [], None
        why = f"{rule.caveat[0].upper()}{rule.caveat[1:]}."
        if rule.kind == "sensitivity":
            conv = convert_hipfire_sensitivity(source, target, original)
            value = conv.get("convertedValue")
            caveats = conv["assumptions"] + conv["caveats"]
            if value is not None:
                why = f"{why} {conv['formula']}."
        elif rule.kind == "key":
            aliases = KEY_ALIASES if source == "valorant" else {v: k for k, v in KEY_ALIASES.items()}
            value = aliases.get(original, original)
        elif rule.kind == "volume":
            number = coerce_number(original)
            value = None if number is None else round(number / 100 if source == "valorant" else number * 100, 2)
        elif rule.val_to_cs2:
            mapping = rule.val_to_cs2 if source == "valorant" else {v: k for k, v in rule.val_to_cs2.items()}
            value = mapping.get(str(original))
        if value is not None:
            try:
                value = normalize_value(setting, value, strict=True)
            except ValueError_:
                value = None
        if setting.controlType == "keybind" and value is not None:
            problem = keybind_problem(store, target, tgt_id, value, flat)
        aligned = value is not None and values_equal(current, value)
        hint_dimensions = {h.dimension for h in setting.goalHints if any(values_equal(v, value) for v in h.prefer)}
        conflicts_with_priority = any(
            (p["direction"] == "deprioritize" and p["dimension"] in hint_dimensions)
            or (p["direction"] == "prioritize" and p["dimension"] not in hint_dimensions
                and any(h.dimension == p["dimension"] and any(values_equal(v, current) for v in h.prefer)
                        for h in setting.goalHints))
            for p in prefs
        )
        if aligned:
            why += f" Your current {setting.exactLabel} already matches."
        elif problem:
            why += f" {problem}"
        elif tgt["deliberate"]:
            why += f" You already chose {tgt['display']} here. Compare both before replacing it."
        elif conflicts_with_priority:
            why += " Compare this with your saved priorities before replacing your current value."
        elif tgt_id in locks or tgt_id in protected:
            why += " Your current protections keep this control unchanged."

        # Accepted suggestions remain observable but do not independently justify another change.
        can_stage = (
            value is not None and value != "" and not aligned and not tgt["deliberate"]
            and (obs["sourceKind"] == "user_manual" or fact) and not conflicts_with_priority
            and tgt_id not in locks and tgt_id not in protected
            and (setting.aiProposable or tgt_id in PERSONAL_TRANSFER_IDS)
            and not availability_problem(store.registry, setting, {**flat, tgt_id: value}, hw)
        )
        score = rule.score + (0.35 if can_stage and not problem else 0.0) - (0.5 if aligned else 0)
        score -= 0.7 if obs["sourceKind"] != "user_manual" else 0
        score += 0.3 if any(p["direction"] == "prioritize" and p["dimension"] in hint_dimensions for p in prefs) else 0
        if rule.dimension in tentative:
            score += 0.15
        basis = "matches your saved setup fact" if fact else obs["sourceLabel"].lower()
        if not fact and obs["sourceKind"] == "user_manual":
            verb = "bound" if rule.kind == "key" else "set"
            based_on = f"You {verb} {obs['label']} to {obs['display']} in {source_name}."
        else:
            based_on = f"{source_label} is {obs['display']} ({basis})."
        candidate = display_value(setting, value) if value is not None else None
        target_check = f"compare {target_label} ({tgt['display']})"
        caution = rule.caveat
        if aligned:
            target_check = f"{target_label} already matches at {candidate}"
        elif candidate is not None:
            target_check = f"compare {target_label}'s {tgt['display']} with {candidate}"
        if problem:
            caution = problem.split(". ", 1)[0].rstrip(".")
        elif not aligned and tgt["deliberate"]:
            caution = "your existing choice stays in place"
        elif conflicts_with_priority:
            caution = "consider your saved priorities before applying"
        elif tgt_id in locks or tgt_id in protected:
            caution = "your protection keeps this setting in place"
        discover_why = f"{based_on[:-1]}, so {target_check} ({caution})."
        assumption = TRANSFER_ASSUMPTIONS.get(rule.kind)
        if assumption and not aligned:
            discover_why += f" This assumes {assumption}."
        result.append({
            "topic": rule.topic, "settingId": tgt_id, "target": tgt,
            "source": {**obs, "confirmedFactId": fact["id"]} if fact else obs,
            "targetValue": value, "targetDisplay": candidate,
            "dimension": rule.dimension, "why": why, "basedOn": based_on,
            "discoverWhy": discover_why,
            "tradeoff": " ".join(caveats) or setting.riskOrTradeoffs,
            "uncertainty": (f"Known: your {source_name} choice. Assumed: {assumption}. Review the fit in {target_name}."
                            if assumption else "Based on this setup choice. Review the suggested fit in your current game."),
            "score": round(score, 3), "canStage": can_stage, "collisionReason": problem, "aligned": aligned,
        })
    return _rank_with_diminishing_returns(store, target, result)


FAMILY_REPEAT_PENALTY = 0.35


def _rank_with_diminishing_returns(store: Store, game: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order by score, discounting each further suggestion from an already-represented menu area.

    A soft penalty rather than a quota: a clearly stronger graphics edit still outranks a weak personal control,
    but several similar-strength edits no longer crowd every slot with one category.
    """
    def family(item: dict[str, Any]) -> str:
        setting = store.require_setting(game, item["settingId"])
        return "keybinds" if setting.controlType == "keybind" else setting.category

    remaining = sorted(items, key=lambda item: (-item["score"], item["settingId"]))
    ordered: list[dict[str, Any]] = []
    taken: dict[str, int] = {}
    while remaining:
        best = max(remaining, key=lambda item: (
            item["score"] - (0 if item["aligned"] else FAMILY_REPEAT_PENALTY * taken.get(family(item), 0)),
            -remaining.index(item),
        ))
        remaining.remove(best)
        ordered.append(best)
        if not best["aligned"]:
            taken[family(best)] = taken.get(family(best), 0) + 1
    return ordered


_GAME_TOKEN = r"(?:valorant|cs2|counter[ -]?strike(?:\s*2)?)"
_TRANSFER_SIGNAL = re.compile(
    r"\b(?:based on|informed by|carry over|migrat\w*|transfer|stage|queue|mirror|match|replicate|adapt|recreat\w*|switch(?:ing)? from"
    r"|same (?:setup|settings|preferences)|tak(?:e|ing) (?:my|the).*into account"
    r"|use (?:my|the).*(?:setup|settings|preferences|config\w*)|consider(?:ing)? (?:my|the|how))\b", re.I
)


def is_personalized_transfer_query(query: str, current_game: str) -> bool:
    q = query.lower()
    other_pattern = r"\bvalorant\b" if current_game == "cs2" else r"\b(?:cs2|counter[ -]?strike)\b"
    if not re.search(other_pattern, q):
        return False
    if _TRANSFER_SIGNAL.search(q):
        return True
    return bool(re.search(r"\b(?:configure|set up|tune|recommend|suggest)\b", q)
                and re.search(r"\b(?:setup|configured|settings|preferences)\b", q)
                and len(re.findall(_GAME_TOKEN, q)) >= 2)
