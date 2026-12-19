from datetime import date

from overhang import contrib


def test_leaderboard_sums_and_skips_rejected():
    items = [{"id": "a", "handle": "@x", "kind": "team_wallet", "token": "MON", "date": "2026-12-03"},
             {"id": "b", "handle": "@x", "kind": "card_error", "token": "WET", "date": "2026-12-04"},
             {"id": "c", "handle": "@y", "kind": "loan", "token": "M", "status": "rejected"},
             {"id": "d", "handle": "@y", "kind": "unlock_schedule", "token": "ONDO", "points": 40, "date": "2026-12-05"}]
    lb = contrib.leaderboard(items, date(2026, 12, 5))
    assert [(l["handle"], l["points"]) for l in lb["leaders"]] == [("@x", 70), ("@y", 40)]
    assert lb["recent"][0]["token"] == "ONDO" and len(lb["recent"]) == 3


def test_pending_without_token_is_empty():
    assert contrib.pending([], token="") == []
