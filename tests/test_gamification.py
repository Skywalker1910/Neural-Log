"""Tests for the Phase 2 gamification system: XP scoring, levels, the streak
multiplier, badges, and the two leaderboards. See docs/progression/GAMIFICATION.md for the
spec these implement.
"""
from datetime import datetime, timedelta

import sqlite3

import achievements

from conftest import register, login


def _survey_path(client):
    """The one path the compatibility view now returns - the shared survey."""
    return client.get("/api/paths").get_json()["paths"][0]


def _answer_all(path, all_yes=True):
    """Build a custom_responses dict that answers every scorable item on a
    Path (skips rating items, same as the real wizard would for a "did
    everything" day)."""
    responses = {}
    for item in path["checklist_items"]:
        if item["type"] == "rating":
            continue
        if item["type"] == "time":
            responses[item["name"]] = item["options"][0]
        else:
            responses[item["name"]] = "Yes" if all_yes else "No"
    return responses


def _submit_checklist(client, date, path, all_yes=True, completion_percent=None):
    """Log a day through PUT /api/days. `completion_percent` is a client claim
    the server must ignore; tests pass one to prove it does."""
    body = {
        "responses": _answer_all(path, all_yes=all_yes),
        "path_id": path["id"],
        "path_name": path["name"],
        "notes": "",
    }
    if completion_percent is not None:
        body["completion_percent"] = completion_percent
    return client.put(f"/api/days/{date}", json=body)


def test_calculate_daily_xp_weights_completed_items_and_skips_rating(app_module):
    items = [
        {"name": "A", "type": "yes-no", "weight": 3},
        {"name": "B", "type": "yes-no", "weight": 1},
        {"name": "C", "type": "rating", "weight": 0},
        {"name": "D", "type": "time", "weight": 1},
    ]
    responses = {"A": "Yes", "B": "No", "C": "5", "D": "05:00 - 05:30 AM"}
    # A completed (weight 3), B answered "No" so not completed, C is a rating
    # (excluded regardless of weight), D is a completed time answer (weight 1)
    assert app_module.calculate_daily_xp(items, responses) == (3 + 1) * app_module.XP_PER_WEIGHT_POINT


def test_compute_level_thresholds(app_module):
    assert app_module.compute_level(0) == (1, 0, 50)
    assert app_module.compute_level(49) == (1, 49, 50)
    assert app_module.compute_level(50) == (2, 0, 150)
    assert app_module.compute_level(199) == (2, 149, 150)
    assert app_module.compute_level(200) == (3, 0, 250)


def test_daily_checklist_awards_weighted_xp_and_first_day_badges(client, app_module):
    register(client)
    survey = _survey_path(client)
    expected_base_xp = sum(
        item["weight"] for item in survey["checklist_items"] if item["type"] != "rating"
    ) * app_module.XP_PER_WEIGHT_POINT

    today = datetime.now().strftime("%Y-%m-%d")
    resp = _submit_checklist(client, today, survey)
    assert resp.status_code == 200

    newly_earned = {b["code"] for b in resp.get_json()["newly_earned_badges"]}
    assert "first-log" in newly_earned
    assert "perfect-day" in newly_earned

    # First day logged -> streak of 1 -> +2% multiplier.
    #
    # Since R7 the total also includes XP paid for the achievements this
    # submission unlocked - those go through the ledger like everything else, so
    # the total is checklist XP PLUS whatever the unlocks were worth.
    expected_checklist_xp = round(expected_base_xp * 1.02)
    unlocked_xp = sum(
        entry["xp_reward"] for entry in achievements.CATALOGUE
        if entry["code"] in newly_earned
    )

    summary = client.get("/api/gamification/summary").get_json()
    assert summary["total_xp"] == expected_checklist_xp + unlocked_xp
    assert unlocked_xp > 0, "unlocking an achievement should be worth something"
    assert summary["current_streak"] == 1
    assert summary["streak_multiplier_pct"] == 2

    earned_codes = {b["code"] for b in summary["badges"] if b["earned"]}
    assert {"first-log", "perfect-day"}.issubset(earned_codes)


def test_resubmitting_same_day_recalculates_instead_of_stacking(client, app_module):
    register(client)
    survey = _survey_path(client)
    today = datetime.now().strftime("%Y-%m-%d")

    _submit_checklist(client, today, survey, all_yes=True)
    first_total = client.get("/api/gamification/summary").get_json()["total_xp"]

    # Resubmit the same day answering "No" to every yes/no item - should
    # replace the day's XP, not add to it. The wake-time item still counts
    # (it's a "time" item, always answered, no yes/no state), so the floor
    # is that item's weight, not zero.
    _submit_checklist(client, today, survey, all_yes=False, completion_percent=0)
    second_total = client.get("/api/gamification/summary").get_json()["total_xp"]

    time_only_base_xp = sum(
        item["weight"] for item in survey["checklist_items"] if item["type"] == "time"
    ) * app_module.XP_PER_WEIGHT_POINT

    # Achievements unlocked by the first submission keep their XP - they are
    # one-off and are never rebuilt, so only the checklist portion is replaced.
    # That is the point of the comparison: the day's XP was recalculated rather
    # than stacked, even though the total did not drop all the way back.
    conn = sqlite3.connect(app_module.DATABASE)
    conn.row_factory = sqlite3.Row
    badge_xp = conn.execute(
        "SELECT COALESCE(SUM(xp), 0) AS n FROM xp_transactions WHERE source = 'badge'"
    ).fetchone()["n"]
    conn.close()

    assert first_total > round(time_only_base_xp * 1.02) + badge_xp
    assert second_total == round(time_only_base_xp * 1.02) + badge_xp


def test_seven_day_streak_unlocks_badge_and_scales_multiplier(client, app_module):
    register(client)
    survey = _survey_path(client)
    today = datetime.now().date()

    last_response = None
    for offset in range(6, -1, -1):  # oldest -> newest, ending today
        day = (today - timedelta(days=offset)).strftime("%Y-%m-%d")
        last_response = _submit_checklist(client, day, survey)

    newly_earned = {b["code"] for b in last_response.get_json()["newly_earned_badges"]}
    assert "week-streak" in newly_earned

    summary = client.get("/api/gamification/summary").get_json()
    assert summary["current_streak"] == 7
    assert summary["streak_multiplier_pct"] == 14  # 7 days * 2% per day


def test_leaderboard_overall_and_monthly_scoping(client, app_module):
    register(client, username="alice")
    register(client, username="bob")

    conn = app_module.get_db_connection()
    alice_id = conn.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()["id"]
    bob_id = conn.execute("SELECT id FROM users WHERE username = 'bob'").fetchone()["id"]

    today = datetime.now().strftime("%Y-%m-%d")
    # Guaranteed to fall in the previous calendar month regardless of run date
    last_month_date = (datetime.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m-%d")

    conn.executemany(
        "INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) VALUES (?, ?, ?, ?, ?)",
        [
            (alice_id, today, 100, 0, 100),
            (bob_id, today, 50, 0, 50),
            (bob_id, last_month_date, 200, 0, 200),
        ],
    )
    conn.commit()
    conn.close()

    login(client, username="alice")

    monthly = client.get("/api/leaderboard/monthly").get_json()["entries"]
    assert [(e["username"], e["total_xp"]) for e in monthly] == [("alice", 100), ("bob", 50)]

    overall = client.get("/api/leaderboard/overall").get_json()["entries"]
    # bob: 50 (this month) + 200 (last month) = 250, ahead of alice's 100
    assert [(e["username"], e["total_xp"]) for e in overall] == [("bob", 250), ("alice", 100)]


def test_leaderboard_rejects_unknown_scope(client):
    register(client)
    resp = client.get("/api/leaderboard/yearly")
    assert resp.status_code == 400


def _log_dates(app_module, user_id, dates):
    conn = app_module.get_db_connection()
    conn.executemany(
        "INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, 'Daily Checklist')",
        [(user_id, day) for day in dates],
    )
    conn.commit()
    return conn


def test_current_streak_edge_cases(app_module):
    """The streak walks newest-first and stops at the first gap. Pinned with an
    explicit as_of so each case means the same thing on any day."""
    as_of = "2026-06-10"
    cases = [
        ([], 0),
        (["2026-06-10"], 1),
        (["2026-06-09"], 1),                       # yesterday still counts
        (["2026-06-08"], 0),                       # two days ago does not
        (["2026-06-10", "2026-06-09", "2026-06-08", "2026-06-06"], 3),
        (["2026-06-10", "2026-06-10", "2026-06-09"], 2),   # duplicates are one day
        (["not-a-date", "2026-06-10", "2026-06-09"], 2),   # junk is skipped
        (["2026-06-11", "2026-06-10", "2026-06-09"], 2),   # after as_of is ignored
    ]
    for user_id, (dates, expected) in enumerate(cases, start=100):
        conn = _log_dates(app_module, user_id, dates)
        try:
            got = app_module.calculate_current_streak(conn, user_id, as_of=as_of)
        finally:
            conn.close()
        assert got == expected, (dates, got)


def test_log_dates_parse_like_strptime(app_module):
    """The fast path must accept and reject exactly what strptime does."""
    for value in ("2026-06-10", "2026-6-1", "2026-02-30", "2026-13-01", "20260610",
                  "2026-W24-3", "", None, "2026-06-10 "):
        try:
            expected = datetime.strptime(value, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            expected = None
        assert app_module._parse_log_date(value) == expected, value
