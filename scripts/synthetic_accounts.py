"""Create a labelled, non-admin synthetic cohort without touching existing accounts."""
import argparse
import json
import os
import random
import re
import secrets
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import habits
import scoring

#: A year: long enough for a realistic history, short enough that a typo in a
#: date cannot seed decades of rows.
MAX_DAYS = 366

PERSONAS = [
    ('strength', 28, 'male', 182, 84, 'bulk', 4, 'strength', 'omnivore', 480, 7000, 90),
    ('endurance', 34, 'female', 168, 62, 'maintain', 5, 'cardio', 'omnivore', 495, 13000, 60),
    ('plant_based', 31, 'unspecified', 174, 70, 'maintain', 3, 'strength', 'plant', 470, 9000, 150),
    ('beginner', 45, 'male', 176, 92, 'cut', 2, 'strength', 'omnivore', 450, 5500, 60),
    ('shift_worker', 39, 'female', 163, 67, 'maintain', 2, 'mobility', 'vegetarian', 390, 8000, 75),
    ('student', 22, 'unspecified', 171, 65, 'maintain', 3, 'strength', 'vegetarian', 420, 6500, 420),
    ('mobility', 62, 'female', 160, 61, 'maintain', 4, 'mobility', 'omnivore', 510, 6000, 180),
    ('hybrid', 36, 'male', 179, 78, 'maintain', 5, 'mixed', 'plant', 485, 11000, 120),
    ('weekend', 42, 'female', 170, 73, 'cut', 2, 'cardio', 'omnivore', 455, 7500, 90),
    ('consistent', 50, 'male', 175, 76, 'maintain', 3, 'mixed', 'vegetarian', 500, 9500, 210),
]


def connect(database):
    connection = sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=rw', uri=True, timeout=1)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    return connection


def insert(connection, table, **values):
    columns = ', '.join(values)
    placeholders = ', '.join('?' for _ in values)
    return connection.execute(f'INSERT INTO {table} ({columns}) VALUES ({placeholders})', tuple(values.values())).lastrowid


#: Synthetic accounts are test_user_001, test_user_002, ... The name carries no
#: batch or persona: users.is_synthetic is what marks them, and the manifest
#: records which batch and persona each one is.
USERNAME_PREFIX = 'test_user_'


def next_number(connection):
    """The first free test_user_ number, so a new batch continues the series."""
    numbers = [int(match.group(1)) for (name,) in connection.execute(
        "SELECT username FROM users WHERE username LIKE 'test\\_user\\_%' ESCAPE '\\'")
        if (match := re.fullmatch(rf'{USERNAME_PREFIX}(\d+)', name))]
    return max(numbers, default=0) + 1


def plan(batch, count=10, first=1):
    if not re.fullmatch(r'[a-z0-9_]{1,20}', batch):
        raise ValueError('Batch must contain 1–20 lowercase letters, digits, or underscores.')
    return [dict(username=f'{USERNAME_PREFIX}{first + index:03d}',
                 persona=PERSONAS[index % 10][0], password=secrets.token_urlsafe(24))
            for index in range(count)]


def write_private(path, payload, exclusive=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=2)
        handle.write('\n')


def validate(connection, accounts):
    for account in accounts:
        if connection.execute('SELECT 1 FROM users WHERE username=?', (account['username'],)).fetchone():
            raise ValueError(f"Refusing to overwrite existing account {account['username']}")
    for table in ('user_profile', 'routines', 'exercise_sets', 'food_entries', 'lifestyle_days', 'learning_sessions'):
        connection.execute(f'SELECT 1 FROM {table} LIMIT 1')
    columns = {row['name'] for row in connection.execute('PRAGMA table_info(users)')}
    if 'is_synthetic' not in columns:
        raise ValueError('users.is_synthetic is missing; deploy migration 024 before seeding.')
    if not connection.execute('SELECT 1 FROM exercises WHERE user_id IS NULL').fetchone():
        raise ValueError('The exercise catalogue must be seeded first.')


def seed_account(connection, account, index, days=28, end=None):
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f'History must be between 1 and {MAX_DAYS} days.')
    persona, age, sex, height, weight, goal, frequency, movement, diet, sleep, steps, study = PERSONAS[index % 10]
    end = end or date.today()
    start = end - timedelta(days=days - 1)
    # The account looks as if it signed up the day its history starts, not
    # today with months of back-filled entries.
    joined = f'{start.isoformat()} 08:{index:02d}:00'
    rng = random.Random(7401 + index)
    marker = f'SYNTHETIC TEST DATA: {persona}; not a real person or a recommendation.'
    password_hash = generate_password_hash(account['password'])
    with connection:
        user_id = insert(connection, 'users', username=account['username'], password_hash=password_hash,
                         email=account['username'] + '@example.invalid', is_admin=0, is_active=1, is_synthetic=1,
                         leaderboard_opt_out=1, selected_path=None, created_at=joined)
        insert(connection, 'user_profile', user_id=user_id, birth_year=end.year - age, sex=sex,
               height_cm=height, activity_level='active' if frequency >= 4 else 'moderate', goal=goal,
               training_days_per_week=frequency, weekly_study_minutes=study, sleep_target_minutes=sleep,
               step_target=steps, water_target_ml=2200 + index * 100,
               onboarded_at=f'{start.isoformat()}T08:{index:02d}:00+00:00')
        categories = ('strength', 'cardio') if movement == 'mixed' else (movement,)
        exercises = []
        for category in categories:
            choices = list(connection.execute('SELECT * FROM exercises WHERE user_id IS NULL AND archived=0 AND category=? ORDER BY slug', (category,)))
            exercises.extend(rng.sample(choices, min(3, len(choices))))
        routine_id = insert(connection, 'routines', user_id=user_id, name=f'[Synthetic] {persona.replace("_", " ").title()}', split_type='custom', notes=marker)
        for position, exercise in enumerate(exercises):
            insert(connection, 'routine_exercises', routine_id=routine_id, exercise_id=exercise['id'], position=position,
                   target_sets=3 if exercise['category'] == 'strength' else 1,
                   target_reps=8 + index % 5 if exercise['category'] == 'strength' else None, notes=marker)
        area = insert(connection, 'learning_areas', user_id=user_id, name=['Languages', 'Programming', 'Music', 'Writing'][index % 4], weekly_target_minutes=study, notes=marker)
        topic = insert(connection, 'learning_topics', user_id=user_id, area_id=area, name='Synthetic practice plan', notes=marker)
        insert(connection, 'goals', user_id=user_id, title=f'[Synthetic] Build a {persona.replace("_", " ")} routine',
               description=marker, category='fitness', metric_name='sessions', target_value=frequency * 4,
               started_on=start.isoformat(), target_date=(end + timedelta(days=28)).isoformat())
        protein = 'tofu-firm' if diet == 'plant' else 'lentils-red-cooked' if diet == 'vegetarian' else 'chicken-breast-cooked'
        slugs = ['rolled-oats', 'banana', protein, 'basmati-rice-cooked', 'lentils-green-cooked']
        foods = {row['slug']: row for row in connection.execute('SELECT * FROM foods WHERE user_id IS NULL AND archived=0')}
        if not all(slug in foods for slug in slugs):
            raise ValueError('Required synthetic menu foods are missing from the catalogue.')
        recipe_food = insert(connection, 'foods', user_id=user_id, slug=f'synthetic-bowl-{index}', name=f'[Synthetic] {diet.title()} bowl',
                             source='recipe', category='prepared', kcal_per_100g=130, protein_per_100g=6,
                             carbs_per_100g=20, fat_per_100g=3, fibre_per_100g=3)
        recipe = insert(connection, 'recipes', user_id=user_id, food_id=recipe_food, name=f'[Synthetic] {diet.title()} bowl', servings=2, total_grams=600,
                        notes=marker, instructions=json.dumps(['Cook the rice.', 'Prepare the protein and lentils.', 'Combine and divide into two servings.']))
        for position, slug in enumerate([protein, 'basmati-rice-cooked', 'lentils-green-cooked']):
            insert(connection, 'recipe_ingredients', recipe_id=recipe, food_id=foods[slug]['id'], grams=200, position=position)
        totals = {name: sum(foods[slug][name] * 2 for slug in [protein, 'basmati-rice-cooked', 'lentils-green-cooked']) / 6
                  for name in ('kcal_per_100g', 'protein_per_100g', 'carbs_per_100g', 'fat_per_100g', 'fibre_per_100g')}
        connection.execute('UPDATE foods SET kcal_per_100g=?, protein_per_100g=?, carbs_per_100g=?, fat_per_100g=?, fibre_per_100g=? WHERE id=?', (*totals.values(), recipe_food))
        survey = habits.load_survey(connection, user_id)
        checkins = []
        for offset in range(days):
            day = end - timedelta(days=days - offset - 1)
            iso = day.isoformat()
            if offset % 7 == 0:
                insert(connection, 'body_measurements', user_id=user_id, date=iso, metric='weight', value=round(weight + (offset / 60) * (1 if goal == 'bulk' else -1 if goal == 'cut' else .1), 1), unit='kg', notes=marker)
            if rng.random() < .08 + (index % 3) * .04 and offset != days - 1:
                continue
            training_day = day.weekday() >= 5 if persona == 'weekend' else day.weekday() in range(frequency)
            if training_day:
                workout = insert(connection, 'workout_sessions', user_id=user_id, date=iso, routine_id=routine_id,
                                 name=f'[Synthetic] {persona} session', notes=marker, duration_seconds=1800 + index * 120,
                                 started_at=iso + 'T17:00:00', finished_at=iso + 'T18:00:00')
                volume, set_count = 0, 0
                for exercise in exercises:
                    for repetition in range(3 if exercise['category'] == 'strength' else 1):
                        strength = exercise['category'] == 'strength'
                        load = round(20 + index * 2 + offset * .2) if strength and exercise['equipment'] != 'bodyweight' else 0
                        reps = 8 + repetition if strength else None
                        insert(connection, 'exercise_sets', session_id=workout, exercise_id=exercise['id'], position=set_count,
                               weight=load if strength else None, weight_unit='kg', reps=reps,
                               duration_seconds=None if strength else (1200 if exercise['category'] == 'cardio' else 240),
                               rpe=6 + index % 3)
                        volume += load * (reps or 0)
                        set_count += 1
                connection.execute('UPDATE workout_sessions SET total_volume=?, total_sets=? WHERE id=?', (volume, set_count, workout))
            factor = .85 + index * .035 + rng.uniform(-.1, .15)
            menu = [('breakfast', foods['rolled-oats']['id'], 80), ('breakfast', foods['banana']['id'], 120),
                    ('lunch', recipe_food, 450), ('dinner', foods[protein]['id'], 200),
                    ('dinner', foods['basmati-rice-cooked']['id'], 250), ('snack', foods['banana']['id'], 120)]
            for meal, food_id, grams in menu:
                insert(connection, 'food_entries', user_id=user_id, date=iso, meal=meal, food_id=food_id, grams=round(grams * factor))
            duration = max(300, int(rng.gauss(sleep, 35)))
            wake = 15 * 60 if persona == 'shift_worker' else 7 * 60
            bed = (wake - duration) % 1440
            insert(connection, 'sleep_entries', user_id=user_id, date=iso, bedtime=f'{bed // 60:02d}:{bed % 60:02d}',
                   wake_time=f'{wake // 60:02d}:00', duration_minutes=duration, quality=rng.randint(2, 5), notes=marker)
            insert(connection, 'lifestyle_days', user_id=user_id, date=iso, steps=max(1000, int(rng.gauss(steps, 1800))),
                   water_ml=rng.randrange(1600, 3100, 100), sunlight_minutes=rng.randint(5, 40), mood=rng.randint(2, 5),
                   stress=rng.randint(1, 4), energy=rng.randint(2, 5), journal=marker + f' Day {offset + 1}: practice, meals and rest.')
            if day.weekday() % 2 == index % 2:
                insert(connection, 'learning_sessions', user_id=user_id, date=iso, topic_id=topic,
                       duration_minutes=max(15, study // 3 + rng.randint(-10, 10)), focus_rating=rng.randint(2, 5), notes=marker)
            responses = {item['name']: ('Yes' if rng.random() < .7 else 'No') for item in survey if item['type'] == 'yes-no'}
            responses.update({item['name']: str(rng.randint(2, 5)) for item in survey if item['type'] == 'rating'})
            # The row a real check-in writes beside daily_log, and what streaks
            # are counted from - without it every synthetic streak is zero.
            activity_id = insert(connection, 'activities', user_id=user_id, date=iso, activity_name='Daily Checklist',
                                 description=f'{len(responses)} of {len(responses)} answered', duration=0,
                                 progress_score=0, notes=marker)
            scoring.record_day(connection, user_id, iso, survey, responses, activity_id=activity_id,
                               source='seed', notes=marker)
            checkins.append((iso, responses))
        scoring.recompute_scores(connection, user_id)
    award_xp(connection, user_id, survey, checkins)
    return user_id


def award_xp(connection, user_id, survey, checkins):
    """Pay out XP, streaks and badges exactly as the app would have.

    Through app.award_daily_xp rather than a copy of its rules, oldest day
    first so each day's streak multiplier is the one it would have had. It
    commits per day, so this runs after the account's own transaction; it is
    idempotent, so a failure part-way can simply be re-run for that account.
    """
    import app  # the app's DATABASE must already be this database; see main()
    for iso, responses in checkins:
        app.award_daily_xp(connection, user_id, iso, survey, responses,
                           app.compute_completion_percent(survey, responses))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--batch', required=True)
    parser.add_argument('--days', type=int, default=28, help='history length ending at --end (ignored with --start)')
    parser.add_argument('--start', type=date.fromisoformat, help='first day of history, YYYY-MM-DD')
    parser.add_argument('--end', type=date.fromisoformat, help='last day of history, YYYY-MM-DD (default today)')
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--production', action='store_true')
    parser.add_argument('--confirm-database', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    end = args.end or date.today()
    days = (end - args.start).days + 1 if args.start else args.days
    if not 1 <= days <= MAX_DAYS:
        parser.error(f'history must be between 1 and {MAX_DAYS} days (got {days})')
    production = args.production or os.environ.get('NEURAL_LOG_ENV') == 'production'
    if production and args.apply and (not args.production or args.confirm_database is None or args.confirm_database.resolve() != args.database.resolve()):
        parser.error('Production writes require --production and --confirm-database matching --database.')
    # award_xp imports the app, which opens DATABASE at import. Point it at the
    # database being seeded so the two can never disagree.
    os.environ['DATABASE'] = str(args.database.resolve())
    connection = connect(args.database)
    try:
        accounts = plan(args.batch, first=next_number(connection))
        validate(connection, accounts)
        if args.manifest.exists():
            parser.error('Manifest already exists; refusing to overwrite credentials or repeat a batch.')
        print(json.dumps({'mode': 'apply' if args.apply else 'dry-run', 'accounts': [entry['username'] for entry in accounts],
                          'from': (end - timedelta(days=days - 1)).isoformat(), 'to': end.isoformat(), 'days': days}))
        if not args.apply:
            return
        manifest = {'batch': args.batch, 'environment': 'production' if production else 'isolated',
                    'created_at': datetime.now(timezone.utc).isoformat(), 'database': str(args.database.resolve()), 'accounts': accounts}
        write_private(args.manifest, manifest, exclusive=True)
        backup = args.manifest.with_suffix('.backup.db')
        descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
        with sqlite3.connect(backup) as target:
            connection.backup(target, pages=128, sleep=.05)
            if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed; no accounts were created.')
        for index, account in enumerate(accounts):
            account['user_id'] = seed_account(connection, account, index, days, end)
            write_private(args.manifest, manifest)
            print(f"Created {account['username']} (id={account['user_id']})", flush=True)
            if production:
                time.sleep(1)
        print(f'Created 10 non-admin accounts. Credentials: {args.manifest}; backup: {backup}')
    finally:
        connection.close()


if __name__ == '__main__':
    main()
