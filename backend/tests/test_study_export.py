from app.study.export import derived_ai_timing, reconstruct_committed


def ts(seconds):
    return f"2026-11-29T21:00:{seconds:02d}.000+00:00"


def test_derived_ai_timing_merges_runs_and_tracks_participant_activity():
    attempt = {"startedAt": ts(1), "finishedAt": ts(20)}
    runs = [
        {"started_at": ts(0), "finished_at": ts(4)},
        {"started_at": ts(3), "finished_at": ts(7)},
        {"started_at": ts(10), "finished_at": ts(14)},
        {"started_at": ts(16), "finished_at": ts(22)},
    ]
    events = [
        {"actor": "participant", "source": "ui", "client_ts": ts(2), "ts_utc": ts(8)},
        {"actor": "experimenter", "source": "api", "client_ts": None, "ts_utc": ts(12)},
        {"actor": "participant", "source": "api", "client_ts": None, "ts_utc": ts(17)},
    ]
    result = derived_ai_timing(attempt, runs, events, ts(21))
    assert result["derived"] is True
    assert result["aiPendingMs"] == 14000
    assert result["aiPendingWithoutParticipantEventsMs"] == 4000
    assert [entry["participantEventCount"] for entry in result["intervals"]] == [1, 0, 1]


def test_replay_checks_the_old_value_chain_and_excludes_outside_rows():
    first = {"values": {"s": 1}, "changeRowId": 1}
    final = {"values": {"s": 2}, "changeRowId": 2}
    rows = [
        {"id": "post-finish", "change_rowid": 3, "game": "cs2", "setting_id": "s",
         "old_value_json": "2", "new_value_json": "3"},
        {"id": "committed", "change_rowid": 2, "game": "cs2", "setting_id": "s",
         "old_value_json": "1", "new_value_json": "2"},
        {"id": "copied", "change_rowid": 1, "game": "cs2", "setting_id": "s",
         "old_value_json": "4", "new_value_json": "1"},
    ]
    assert reconstruct_committed(first, final, rows, "cs2")["matches"]
    rows[1]["old_value_json"] = "9"
    result = reconstruct_committed(first, final, rows, "cs2")
    assert not result["matches"]
    assert result["differences"] == []
    assert result["eventChainIssues"][0]["eventId"] == "committed"
