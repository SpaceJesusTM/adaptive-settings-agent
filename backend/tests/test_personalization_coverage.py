"""Cross-game personalization coverage (personal controls, graphics, abstention) and Discover card lifecycle."""
from contextlib import closing

import pytest

from app.domain.cross_game import (
    CROSSHAIR_COLORS, PERSONAL_TRANSFER_IDS, TRANSFERS, compare_cross_game, validate_cross_game_mappings,
)
from app.domain.store import Change
from .conftest import set_condition, value_of
from .test_personalization_cross_game import record, run_chat

GAME = "cs2"
DISCOVER = "/api/games/cs2/relevant-now"
VSYNC = "cs2.video.vsync"
DUCK = "cs2.kbmouse.key_duck"
XHAIR = "cs2.crosshair.xhair_color_hex"
MASTER = "cs2.audio.master_volume"
MUSIC = "cs2.audio.master_music_volume"
HRTF_TARGET = "cs2.audio.perspective_correction"

# The developer rehearsal's A1 edits that differ from VALORANT's defaults. Sensitivity 0.35, ping Z and
# center dot Off are the source defaults, so they are deliberately absent.
PERSONAL_HISTORY = [
    ("val.controls.key_crouch", "C"),
    ("val.crosshair.primary_color", "cyan"),
    ("val.audio.overall_volume", 70),
    ("val.audio.music_overall_volume", 30),
    ("val.audio.enable_hrtf", "on"),
]
GRAPHICS_HISTORY = [
    ("val.video.vsync", "off"),
    ("val.video.anti_aliasing", "msaa_2x"),
    ("val.video.material_quality", "low"),
    ("val.video.texture_quality", "med"),
    ("val.video.bloom", "off"),
]
DEFAULTS_ONLY = [
    ("val.general.sensitivity_aim", 0.35),
    ("val.controls.key_ping", "Z"),
    ("val.crosshair.primary_center_dot", "off"),
    ("val.controls.key_crouch", "Left Ctrl"),
]


def opportunities(services, game="cs2"):
    with closing(services.store.connect()) as conn:
        return {o["settingId"]: o for o in compare_cross_game(
            services.store, services.profile, conn,
            query="Based on how I configured VALORANT, help me configure CS2 to suit my preferences.",
            current_game=game)["opportunities"]}


def cards(response):
    return {c["settingId"]: c for c in response.json()["items"]}


def active_ids(response):
    data = response.json()
    ids = {c["settingId"] for c in data["items"] if c["state"] in ("suggested", "changed")}
    assert len(ids) == data["activeCount"]
    return ids


def test_all_transfer_targets_exist_in_catalogues(services):
    assert validate_cross_game_mappings(services.store.registry) == []
    assert {DUCK, XHAIR, MASTER, MUSIC} <= PERSONAL_TRANSFER_IDS
    assert all(value in {"#FFFFFF", "#00FF00", "#FFFF00", "#00FFFF", "#FF0000"} for value in CROSSHAIR_COLORS.values())
    assert not any(rule.cs2 == HRTF_TARGET and rule.kind != "inspect" for rule in TRANSFERS)


def test_personal_control_history_yields_stageable_candidates(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", PERSONAL_HISTORY)
    found = opportunities(services)

    assert found[XHAIR]["targetValue"] == "#00FFFF" and found[XHAIR]["canStage"]
    assert found[MASTER]["targetValue"] == 0.7 and found[MASTER]["canStage"]
    assert found[MUSIC]["targetValue"] == 0.3 and found[MUSIC]["canStage"]
    # The key the participant bound is carried over, but CS2 Chat Wheel 1 already uses C, so it needs a free key.
    assert found[DUCK]["targetValue"] == "C" and found[DUCK]["canStage"]
    assert "Chat Wheel 1" in found[DUCK]["collisionReason"]
    # HRTF has no matching CS2 control, so it stays a read-only comparison.
    assert found[HRTF_TARGET]["targetValue"] is None and not found[HRTF_TARGET]["canStage"]

    view = client.get(DISCOVER)
    shown = cards(view)
    assert 3 <= len(shown) <= 4
    assert {DUCK, XHAIR, MASTER, MUSIC} & set(shown), "personal controls should surface without any graphics edit"
    for sid in {DUCK, XHAIR, MASTER, MUSIC} & set(shown):
        card = shown[sid]
        assert card["crossGame"]
        assert "VALORANT" in card["why"] and "assumes" in card["why"]


def test_personal_control_discover_text_separates_known_from_assumed(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.controls.key_crouch", "C")])
    card = cards(client.get(DISCOVER))[DUCK]
    assert card["basedOn"] == ["You bound Crouch to C in VALORANT."]
    assert "You bound Crouch to C in VALORANT" in card["why"]
    assert "assumes the same key is comfortable" in card["why"]
    assert card["uncertainty"].startswith("Known: your VALORANT choice. Assumed:")
    assert "Chat Wheel 1" in card["collisionReason"]


def test_personal_control_stage_requires_free_key_and_never_overwrites(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.controls.key_crouch", "C")])
    card = cards(client.get(DISCOVER))[DUCK]
    proposal = client.post(DISCOVER + "/stage", json={"cardId": card["cardId"]}).json()
    item = proposal["items"][0]
    assert item["proposedValue"] == "C" and "Chat Wheel 1" in item["collisionReason"]
    path = f"/api/proposals/{proposal['id']}"
    assert client.post(path + "/apply", json={"itemIds": [item["id"]]}).status_code == 409
    assert value_of(services, GAME, DUCK)["value"] == "CTRL"
    assert value_of(services, GAME, "cs2.kbmouse.key_chat_wheel_1")["value"] == "C"
    assert client.patch(path + f"/items/{item['id']}", json={"value": "F9"}).status_code == 200
    assert client.post(path + "/apply", json={"itemIds": [item["id"]]}).status_code == 200
    assert value_of(services, GAME, DUCK)["value"] == "F9"
    assert value_of(services, GAME, "cs2.kbmouse.key_chat_wheel_1")["value"] == "C"


def test_crosshair_color_and_volume_stage_and_apply(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.crosshair.primary_color", "cyan"), ("val.audio.overall_volume", 70)])
    shown = cards(client.get(DISCOVER))
    for sid, expected in ((XHAIR, "#00FFFF"), (MASTER, 0.7)):
        proposal = client.post(DISCOVER + "/stage", json={"cardId": shown[sid]["cardId"]}).json()
        assert proposal["items"][0]["proposedValue"] == expected
        assert value_of(services, GAME, sid)["value"] != expected
        done = client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [proposal["items"][0]["id"]]})
        assert done.status_code == 200, done.text
        assert value_of(services, GAME, sid)["value"] == expected


def test_unshared_crosshair_colors_are_not_converted(services):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.crosshair.primary_color", "pink")])
    assert opportunities(services)[XHAIR]["targetValue"] is None
    assert not opportunities(services)[XHAIR]["canStage"]


def test_broad_chat_stages_personal_controls_without_graphics_history(services, client):
    set_condition(services, "adaptive", aiMode="fallback", selectedGame=GAME)
    record(services.store, "valorant", PERSONAL_HISTORY)
    result = run_chat(client, "Based on how I configured VALORANT, help me configure CS2 to suit my preferences.")["result"]
    staged = {r["settingId"] for r in result["recommendations"]}
    assert staged and staged <= {XHAIR, MASTER, MUSIC}, staged
    assert DUCK not in staged, "broad staging skips a key that collides with an existing binding"
    proposal = client.get(f"/api/proposals/{result['stagedProposalId']}").json()
    assert all(item["status"] == "pending" for item in proposal["items"])
    assert value_of(services, GAME, XHAIR)["value"] == "#00FF00"


def test_graphics_heavy_history_still_ranks_graphics_first(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", GRAPHICS_HISTORY)
    shown = list(cards(client.get(DISCOVER)))
    assert shown and all(sid.startswith("cs2.video.") for sid in shown), shown
    assert {"cs2.video.vsync", "cs2.video.msaa"} <= set(shown)


def test_mixed_history_ranks_across_categories_without_a_quota(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", GRAPHICS_HISTORY + PERSONAL_HISTORY)
    shown = list(cards(client.get(DISCOVER)))
    assert len(shown) <= 4
    assert any(sid.startswith("cs2.video.") for sid in shown)
    assert any(not sid.startswith("cs2.video.") for sid in shown), shown
    assert "cs2.video.vsync" in shown


def test_defaults_only_history_abstains(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", DEFAULTS_ONLY)
    assert not opportunities(services)
    assert not any(c.get("triggerGroup") == "cross_game" for c in client.get(DISCOVER).json()["items"])
    # Even a deliberate round trip back to the default carries no preference.
    record(services.store, "valorant", [("val.controls.key_crouch", "C"), ("val.controls.key_crouch", "Left Ctrl")])
    assert DUCK not in opportunities(services)


def test_source_defaults_are_the_a1_values_that_were_not_changed(services):
    registry = services.store.registry
    assert registry.setting("valorant", "val.general.sensitivity_aim").sampleInitialValue == 0.35
    assert registry.setting("valorant", "val.controls.key_ping").sampleInitialValue == "Z"
    assert registry.setting("valorant", "val.crosshair.primary_center_dot").sampleInitialValue == "off"


# --- Discover lifecycle: a suggested target that now holds the committed value leaves the active list -----------------


def edit_vsync(services, client, route, first):
    if route == "manual":
        assert client.put(f"/api/games/{GAME}/settings/{VSYNC}", json={"value": "0"}).status_code == 200
    elif route == "chat":
        proposal = services.proposals.create(GAME, source="ai", run_id=None, title="Chat suggestion",
                                             items=[{"settingId": VSYNC, "proposedValue": "0"}])
        done = client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [proposal["items"][0]["id"]]})
        assert done.status_code == 200, done.text
    else:
        proposal = client.post(DISCOVER + "/stage", json={"cardId": cards(first)[VSYNC]["cardId"]}).json()
        done = client.post(f"/api/proposals/{proposal['id']}/apply", json={"itemIds": [proposal["items"][0]["id"]]})
        assert done.status_code == 200, done.text


@pytest.mark.parametrize("route", ["chat", "manual", "discover"])
def test_card_resolves_when_target_is_committed_by_any_route(services, client, route):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.video.vsync", "off"), ("val.video.anti_aliasing", "msaa_2x")])
    first = client.get(DISCOVER)
    assert cards(first)[VSYNC]["state"] == "suggested" and cards(first)[VSYNC]["kind"] == "change"
    edit_vsync(services, client, route, first)
    assert value_of(services, GAME, VSYNC)["value"] == "0"
    for response in (client.get(DISCOVER), client.post(DISCOVER + "/refresh"), client.get(DISCOVER),
                     client.post(DISCOVER + "/refresh")):
        assert VSYNC not in active_ids(response)
        assert not any("already matches" in c["why"] for c in response.json()["items"] if c["state"] == "suggested")


def test_stored_card_reads_applied_before_any_refresh(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.video.vsync", "off")])
    client.get(DISCOVER)
    # A direct store write skips the route-level Discover sync, so the stored card must still read as resolved.
    services.store.manual_change(GAME, [Change(VSYNC, "0")])
    stored = cards(client.get(DISCOVER))[VSYNC]
    assert stored["state"] == "applied" and VSYNC not in active_ids(client.get(DISCOVER))


def test_reverting_the_committed_value_can_reopen_the_suggestion(services, client):
    set_condition(services, "adaptive", selectedGame=GAME)
    record(services.store, "valorant", [("val.video.vsync", "off")])
    assert client.put(f"/api/games/{GAME}/settings/{VSYNC}", json={"value": "0"}).status_code == 200
    assert VSYNC not in active_ids(client.get(DISCOVER))
    assert client.put(f"/api/games/{GAME}/settings/{VSYNC}", json={"value": "1"}).status_code == 200
    assert VSYNC in active_ids(client.post(DISCOVER + "/refresh"))

