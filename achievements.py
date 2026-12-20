"""The achievement catalogue.

WHY THESE ARE DATA RATHER THAN LAMBDAS
--------------------------------------
The Phase 2 badges were eight dicts each carrying a `check(ctx)` callable. That
works for deciding "earned or not" and cannot do anything else - in particular it
cannot say HOW CLOSE you are, because a lambda returning False tells you nothing
about the distance to True.

R7 asks for an unlock UI, and an unlock UI that cannot show progress is just a
list of things you do not have. So an achievement is now a metric name and a
threshold. "Earned" is `ctx[metric] >= threshold`, and progress falls out of the
same two numbers for free.

It also makes tiers almost free: bronze, silver and gold versions of one idea are
the same metric at three thresholds, rather than three near-identical lambdas.

THE CATALOGUE LIVES IN THE DATABASE
-----------------------------------
Synced into the `achievements` table on startup, the same arrangement as the
exercise and food libraries. The rules stay here in Python; what is stored is the
catalogue the UI groups, filters and shows progress against.

LEGACY CODES ARE PRESERVED
--------------------------
`user_badges` rows reference these codes, so the original eight keep theirs
exactly. Renaming one would silently un-earn it for everyone who had it.
"""
import logging

import xp_config as cfg

_log = logging.getLogger(__name__)

BRONZE, SILVER, GOLD = 'bronze', 'silver', 'gold'

# metric -> the context key it reads. Every achievement is "ctx[metric] >= threshold".
CATALOGUE = [
    # --- consistency: the original eight, re-expressed ----------------------
    dict(code='first-log', name='First Steps', category='consistency', tier=BRONZE,
         description='Logged your first daily checklist.',
         metric='total_days', threshold=1, xp_reward=10),
    dict(code='week-streak', name='One Week Strong', category='consistency', tier=BRONZE,
         description='Reached a 7-day streak.',
         metric='current_streak', threshold=7, xp_reward=25),
    dict(code='month-streak', name='Consistency Master', category='consistency', tier=GOLD,
         description='Reached a 30-day streak.',
         metric='current_streak', threshold=30, xp_reward=100),
    dict(code='century', name='Century Club', category='consistency', tier=GOLD,
         description='Logged 100 days.',
         metric='total_days', threshold=100, xp_reward=150),
    dict(code='custom-path', name='Path Finder', category='consistency', tier=BRONZE,
         description='Created your own custom Path.',
         metric='has_custom_path', threshold=1, xp_reward=15),
    dict(code='perfect-day', name='Perfectionist', category='consistency', tier=SILVER,
         description='Completed 100% of a daily checklist.',
         metric='completion_percent_today', threshold=100, xp_reward=30),

    # --- mastery ------------------------------------------------------------
    dict(code='level-5', name='Leveling Up', category='mastery', tier=SILVER,
         description='Reached level 5.',
         metric='level', threshold=5, xp_reward=40),
    dict(code='level-10', name='Double Digits', category='mastery', tier=GOLD,
         description='Reached level 10.',
         metric='level', threshold=10, xp_reward=100),

    # Rewards evidence over assertion, the same principle the XP rates encode:
    # a total built from logged work is worth more than one built from ticking.
    dict(code='evidence-1000', name='Receipts', category='mastery', tier=SILVER,
         description='Earned 1,000 XP from logged work rather than ticked boxes.',
         metric='measured_xp', threshold=1000, xp_reward=50),
    dict(code='goal-achieved', name='Finisher', category='mastery', tier=SILVER,
         description='Marked a goal as achieved.',
         metric='goals_achieved', threshold=1, xp_reward=40),

    # --- training -----------------------------------------------------------
    dict(code='first-workout', name='Rack Pulled', category='training', tier=BRONZE,
         description='Logged your first workout.',
         metric='workouts', threshold=1, xp_reward=15),
    dict(code='workouts-25', name='Regular', category='training', tier=SILVER,
         description='Logged 25 workouts.',
         metric='workouts', threshold=25, xp_reward=60),
    dict(code='workouts-100', name='Iron Habit', category='training', tier=GOLD,
         description='Logged 100 workouts.',
         metric='workouts', threshold=100, xp_reward=150),
    dict(code='volume-100k', name='Six Figures', category='training', tier=GOLD,
         description='Moved 100,000 kg of total volume.',
         metric='total_volume', threshold=100000, xp_reward=120),

    # --- learning -----------------------------------------------------------
    dict(code='first-study', name='Opened the Book', category='learning', tier=BRONZE,
         description='Logged your first study session.',
         metric='study_sessions', threshold=1, xp_reward=15),
    dict(code='study-10h', name='Ten Hours Deep', category='learning', tier=SILVER,
         description='Studied for 10 hours in total.',
         metric='study_minutes', threshold=600, xp_reward=50),
    dict(code='study-100h', name='Hundred Hours', category='learning', tier=GOLD,
         description='Studied for 100 hours in total.',
         metric='study_minutes', threshold=6000, xp_reward=150),

    # --- lifestyle ----------------------------------------------------------
    dict(code='first-night', name='Lights Out', category='lifestyle', tier=BRONZE,
         description='Logged your first night of sleep.',
         metric='nights_logged', threshold=1, xp_reward=10),
    dict(code='nights-30', name='Well Rested', category='lifestyle', tier=SILVER,
         description='Logged 30 nights of sleep.',
         metric='nights_logged', threshold=30, xp_reward=60),
    dict(code='steps-target-10', name='On Your Feet', category='lifestyle', tier=BRONZE,
         description='Hit your step target on 10 days.',
         metric='days_at_step_target', threshold=10, xp_reward=30),

    # --- nutrition ----------------------------------------------------------
    dict(code='first-meal', name='Weighed and Measured', category='nutrition', tier=BRONZE,
         description='Logged your first day of food.',
         metric='days_food_logged', threshold=1, xp_reward=10),
    dict(code='food-30', name='Tracked a Month', category='nutrition', tier=SILVER,
         description='Logged food on 30 days.',
         metric='days_food_logged', threshold=30, xp_reward=60),
    dict(code='first-recipe', name='Home Cook', category='nutrition', tier=BRONZE,
         description='Built a dish from its ingredients.',
         metric='recipes', threshold=1, xp_reward=20),

    # --- pulse --------------------------------------------------------------
    # Things done by talking to Pulse inside the app. Read from `ai_actions`,
    # where every applied change is one row: `via IS NULL` is Pulse itself (a
    # connected app's changes are counted under technology), and an undone
    # change does not count - taking it back means it did not happen.
    dict(code='pulse-first-change', name='Said and Done', category='pulse', tier=BRONZE,
         description='Made your first change by telling Pulse.',
         metric='pulse_changes', threshold=1, xp_reward=10),
    dict(code='pulse-meal', name='Told, Not Typed', category='pulse', tier=BRONZE,
         description='Logged a meal with Pulse.',
         metric='pulse_meals', threshold=1, xp_reward=10),
    dict(code='pulse-photo-meal', name='Snap and Log', category='pulse', tier=BRONZE,
         description='Logged a meal from a photo of your plate.',
         metric='pulse_photo_meals', threshold=1, xp_reward=15),
    dict(code='pulse-workout', name='Spoken Sets', category='pulse', tier=BRONZE,
         description='Logged a workout with Pulse.',
         metric='pulse_workouts', threshold=1, xp_reward=15),
    dict(code='pulse-checkin', name='Check-in Chat', category='pulse', tier=BRONZE,
         description='Answered the daily check-in with Pulse.',
         metric='pulse_checkins', threshold=1, xp_reward=15),
    dict(code='pulse-memory', name='Noted', category='pulse', tier=BRONZE,
         description='Asked Pulse to remember something about you.',
         metric='pulse_memories', threshold=1, xp_reward=10),
    dict(code='pulse-study-plan', name='Planned Ahead', category='pulse', tier=SILVER,
         description='Saved a study plan Pulse built with you.',
         metric='pulse_study_plans', threshold=1, xp_reward=25),
    dict(code='pulse-changes-50', name='Fluent', category='pulse', tier=SILVER,
         description='Made 50 changes by telling Pulse.',
         metric='pulse_changes', threshold=50, xp_reward=50),
    dict(code='pulse-changes-250', name='Second Nature', category='pulse', tier=GOLD,
         description='Made 250 changes by telling Pulse.',
         metric='pulse_changes', threshold=250, xp_reward=120),

    # --- technology ---------------------------------------------------------
    # Setting the app up and reaching it from elsewhere. More arrive with new
    # features; each is one metric in build_context and one entry here.
    dict(code='tour-complete', name='Shown Around', category='technology', tier=BRONZE,
         description='Finished the app tour.',
         metric='tour_completed', threshold=1, xp_reward=20),
    dict(code='pulse-tutorial', name='First Conversation', category='technology', tier=BRONZE,
         description='Finished the Pulse tutorial.',
         metric='pulse_tutorial_completed', threshold=1, xp_reward=15),
    dict(code='push-enabled', name='Within Reach', category='technology', tier=BRONZE,
         description='Turned on Pulse notifications on a device.',
         metric='push_devices', threshold=1, xp_reward=10),
    dict(code='connect-claude', name='Hello, Claude', category='technology', tier=BRONZE,
         description='Connected Neural Log to Claude.',
         metric='claude_connected', threshold=1, xp_reward=25),
    dict(code='connect-chatgpt', name='Hello, ChatGPT', category='technology', tier=BRONZE,
         description='Connected Neural Log to ChatGPT.',
         metric='chatgpt_connected', threshold=1, xp_reward=25),
    dict(code='connect-both', name='Multi-platform', category='technology', tier=SILVER,
         description='Connected both Claude and ChatGPT.',
         metric='platforms_connected', threshold=2, xp_reward=50),
    dict(code='remote-first-change', name='Remote Control', category='technology', tier=SILVER,
         description='Logged something from a connected app.',
         metric='remote_changes', threshold=1, xp_reward=30),
    dict(code='remote-changes-25', name='From Anywhere', category='technology', tier=GOLD,
         description='Made 25 changes from connected apps.',
         metric='remote_changes', threshold=25, xp_reward=80),
]

CATEGORIES = ('consistency', 'training', 'nutrition', 'lifestyle', 'learning', 'mastery',
              'pulse', 'technology')


def sync_catalogue(conn):
    """Insert or update the catalogue. Returns (added, updated).

    Idempotent, like the exercise and food library syncs. An achievement dropped
    from the catalogue is archived rather than deleted, because user_badges rows
    point at its code and deleting would orphan somebody's unlock.
    """
    existing = {row['code']: row for row in conn.execute('SELECT * FROM achievements')}

    added = updated = 0
    for position, entry in enumerate(CATALOGUE):
        values = (entry['name'], entry['description'], entry['category'],
                  entry['tier'], entry.get('xp_reward', 0), entry.get('threshold'),
                  entry.get('icon'), position)

        current = existing.get(entry['code'])
        if current is None:
            conn.execute(
                'INSERT INTO achievements (code, name, description, category, tier, '
                'xp_reward, threshold, icon, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (entry['code'], *values),
            )
            added += 1
            continue

        unchanged = (
            current['name'] == values[0] and current['description'] == values[1]
            and current['category'] == values[2] and current['tier'] == values[3]
            and current['xp_reward'] == values[4] and current['threshold'] == values[5]
            and current['position'] == values[7] and not current['archived']
        )
        if unchanged:
            continue

        conn.execute(
            'UPDATE achievements SET name = ?, description = ?, category = ?, tier = ?, '
            'xp_reward = ?, threshold = ?, icon = ?, position = ?, archived = 0 '
            'WHERE code = ?',
            (*values, entry['code']),
        )
        updated += 1

    shipped = {entry['code'] for entry in CATALOGUE}
    for code, row in existing.items():
        if code not in shipped and not row['archived']:
            conn.execute('UPDATE achievements SET archived = 1 WHERE code = ?', (code,))

    conn.commit()
    return added, updated


def build_context(conn, user_id, completion_percent_today=0, has_custom_path=False,
                  total_days=0, current_streak=0, total_xp=0, level=1):
    """Every number the catalogue can test against.

    Gathered in one pass rather than per achievement: twenty-odd achievements
    sharing eight metrics would otherwise mean twenty-odd near-identical queries
    on every checklist submission.
    """
    def scalar(sql, default=0):
        try:
            row = conn.execute(sql, (user_id,)).fetchone()
            return (row[0] if row and row[0] is not None else default)
        except Exception:
            # A workspace whose tables do not exist yet must not break unlocking
            # for the ones that do.
            return default

    def counts(sql, keys):
        """One row of several counts, as a dict. Zeros if the table is missing."""
        try:
            row = conn.execute(sql, (user_id,)).fetchone()
        except Exception:
            row = None
        return {key: (row[i] or 0) if row else 0 for i, key in enumerate(keys)}

    # Applied changes only: an undone one is a change that did not happen. One
    # pass over the person's ai_actions rows rather than a query per badge.
    pulse = counts(
        "SELECT "
        "SUM(CASE WHEN via IS NULL THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type IN ('meal', 'photo_meal') THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type = 'photo_meal' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type = 'workout' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type = 'checkin' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type = 'remember' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NULL AND action_type = 'study_plan' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN via IS NOT NULL THEN 1 ELSE 0 END) "
        "FROM ai_actions WHERE user_id = ? AND status = 'applied'",
        ('pulse_changes', 'pulse_meals', 'pulse_photo_meals', 'pulse_workouts',
         'pulse_checkins', 'pulse_memories', 'pulse_study_plans', 'remote_changes'))

    # Any grant ever made, revoked or not: disconnecting later should not make
    # "you connected Claude" untrue, and the badge is kept regardless.
    grants = counts(
        "SELECT "
        "SUM(CASE WHEN app = 'Claude' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN app = 'ChatGPT' THEN 1 ELSE 0 END), "
        "COUNT(DISTINCT CASE WHEN app IN ('Claude', 'ChatGPT') THEN app END) "
        "FROM oauth_grants WHERE user_id = ?",
        ('claude_connected', 'chatgpt_connected', 'platforms_connected'))

    # Migration 037 (the app tour). Missing in an older database, which counts()
    # and scalar() both read as "not done yet".
    tutorial = counts(
        'SELECT CASE WHEN completed_at IS NOT NULL THEN 1 ELSE 0 END, '
        'CASE WHEN pulse_completed_at IS NOT NULL THEN 1 ELSE 0 END '
        'FROM user_tutorials WHERE user_id = ?',
        ('tour_completed', 'pulse_tutorial_completed'))

    return {
        **pulse,
        **grants,
        **tutorial,
        'push_devices': scalar('SELECT COUNT(*) FROM push_subscriptions WHERE user_id = ?'),

        'total_days': total_days,
        'current_streak': current_streak,
        'total_xp': total_xp,
        'level': level,
        'has_custom_path': 1 if has_custom_path else 0,
        'completion_percent_today': completion_percent_today,

        # Counts sessions with real work in them, matching the XP floor. A
        # session holding nothing but a warm-up earns no XP, so it should not
        # unlock "logged your first workout" either.
        'workouts': scalar(
            'SELECT COUNT(*) FROM workout_sessions s WHERE s.user_id = ? AND EXISTS ('
            'SELECT 1 FROM exercise_sets x WHERE x.session_id = s.id AND x.is_warmup = 0)'),
        'total_volume': scalar(
            'SELECT COALESCE(SUM(total_volume), 0) FROM workout_sessions WHERE user_id = ?'),

        # Both respect the XP floor. A three-minute session is opening a book and
        # closing it: it earns no XP, so it should not unlock "logged your first
        # study session" either, and it should not creep into an hours total.
        'study_sessions': scalar(
            'SELECT COUNT(*) FROM learning_sessions WHERE user_id = ? '
            f'AND duration_minutes >= {cfg.MIN_STUDY_MINUTES}'),
        'study_minutes': scalar(
            'SELECT COALESCE(SUM(duration_minutes), 0) FROM learning_sessions '
            f'WHERE user_id = ? AND duration_minutes >= {cfg.MIN_STUDY_MINUTES}'),

        # Same floor as the XP rule: a one-hour "night" is a typo or a nap,
        # and should not unlock an achievement any more than it earns XP.
        'nights_logged': scalar(
            'SELECT COUNT(*) FROM sleep_entries WHERE user_id = ? AND '
            'duration_minutes >= {}'.format(cfg.MIN_SLEEP_MINUTES)),
        'days_at_step_target': scalar(
            'SELECT COUNT(*) FROM lifestyle_days WHERE user_id = ? AND steps >= 8000'),

        'days_food_logged': scalar(
            'SELECT COUNT(DISTINCT date) FROM food_entries WHERE user_id = ?'),
        'recipes': scalar('SELECT COUNT(*) FROM recipes WHERE user_id = ?'),

        'goals_achieved': scalar(
            "SELECT COUNT(*) FROM goals WHERE user_id = ? AND status = 'achieved'"),
        'measured_xp': scalar(
            "SELECT COALESCE(SUM(xp), 0) FROM xp_transactions "
            "WHERE user_id = ? AND evidence = 'measured'"),
    }


def progress_for(entry, ctx):
    """(current, threshold, fraction) for one achievement."""
    threshold = entry.get('threshold') or 1
    current = ctx.get(entry['metric'], 0) or 0
    return current, threshold, min(1.0, current / threshold) if threshold else 0.0


def is_earned(entry, ctx):
    current, threshold, _ = progress_for(entry, ctx)
    return current >= threshold


def evaluate(conn, user_id, ctx):
    """Unlock anything newly earned. Returns the newly-earned entries.

    Awarding the XP is the caller's job, so that this stays a pure decision about
    what was unlocked and the ledger write happens where the connection is being
    committed.
    """
    already = {
        row['badge_code'] for row in conn.execute(
            'SELECT badge_code FROM user_badges WHERE user_id = ?', (user_id,))
    }

    newly_earned = []
    for entry in CATALOGUE:
        if entry['code'] in already:
            continue
        if is_earned(entry, ctx):
            conn.execute(
                'INSERT OR IGNORE INTO user_badges (user_id, badge_code) VALUES (?, ?)',
                (user_id, entry['code']),
            )
            newly_earned.append(entry)

    return newly_earned


def evaluate_quietly(evaluate_badges, conn, user_id):
    """Run the injected app.evaluate_badges after a Pulse or MCP write.

    Those paths save first and unlock second, so a failure here must never turn
    a saved change into an error: it is logged and the unlock waits for the next
    save. Returns the newly-earned entries, or [] on failure.
    """
    if evaluate_badges is None or user_id is None:
        return []
    try:
        return evaluate_badges(conn, user_id) or []
    except Exception:  # noqa: BLE001 - an unlock is never worth a failed request
        _log.exception('Achievement evaluation failed for user %s', user_id)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []


def with_progress(conn, user_id, ctx):
    """The whole catalogue, each entry marked earned or with its progress.

    This is what makes an unlock UI possible: a locked achievement can say "18 of
    30 nights" rather than just sitting there greyed out.
    """
    earned = {
        row['badge_code'] for row in conn.execute(
            'SELECT badge_code FROM user_badges WHERE user_id = ?', (user_id,))
    }

    out = []
    for entry in CATALOGUE:
        current, threshold, fraction = progress_for(entry, ctx)
        is_unlocked = entry['code'] in earned
        out.append({
            'code': entry['code'],
            'name': entry['name'],
            'description': entry['description'],
            'category': entry['category'],
            'tier': entry['tier'],
            'xp_reward': entry.get('xp_reward', 0),
            'earned': is_unlocked,
            'current': current if not is_unlocked else threshold,
            'threshold': threshold,
            'progress': 1.0 if is_unlocked else round(fraction, 3),
        })
    return out
