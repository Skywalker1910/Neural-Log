"""Query counts and timings for the hot read endpoints, on a throwaway database.

The load benchmark (scripts/benchmark.py, docs/operations/BENCHMARKING.md) answers "how many
people does one instance hold". This answers a narrower question, fast and
in-process: how many SQL statements does each hot endpoint run, and how long does
it take, at a given number of accounts. Use it before and after touching a query.

    python scripts/measure_queries.py [accounts]      # default 1000

Builds .tmp/measure/neural_log.db from scratch (every migration plus the seed
data), adds `accounts` synthetic users with 200 days of check-ins each (half of
them on a live streak, all visible on the leaderboard), and one viewer with 10
goals, 10 routines and 5 study plans. Prints the statement count and the median
of five requests per endpoint. Never touches a real database: DATABASE is pointed
at the throwaway file before the app is imported.
"""
import os, sys, time, shutil, sqlite3, statistics
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
work = ROOT / '.tmp' / 'measure'
shutil.rmtree(work, ignore_errors=True)
work.mkdir(parents=True)
os.environ.update(DATABASE=str(work / 'neural_log.db'), SECRET_KEY='measure', FLASK_DEBUG='0',
                  OPENAI_API_KEY='')
os.chdir(work)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402

A.app.config.update(TESTING=True)
today = date.today()

conn = A.get_db_connection()
users = []
for i in range(N):
    cur = conn.execute("INSERT INTO users (username, password_hash, is_active, leaderboard_opt_out) "
                       "VALUES (?, 'x', 1, 0)", (f'bench{i}',))
    users.append(cur.lastrowid)
acts, xps = [], []
for k, uid in enumerate(users):
    end = today if k % 2 == 0 else today - timedelta(days=5)   # half on a live streak
    for d in range(200):
        day = (end - timedelta(days=d)).isoformat()
        acts.append((uid, day, 'Daily Checklist'))
        xps.append((uid, day, 50, 0, 50))
conn.executemany('INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, ?)', acts)
conn.executemany('INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) '
                 'VALUES (?, ?, ?, ?, ?)', xps)
conn.commit()

viewer = conn.execute("INSERT INTO users (username, password_hash, is_active) VALUES ('viewer', 'x', 1)").lastrowid
ex = [r['id'] for r in conn.execute('SELECT id FROM exercises LIMIT 6')]
habit_ids = [r['id'] for r in conn.execute('SELECT id FROM habits WHERE is_core = 1 LIMIT 3')]
for g in range(10):
    gid = conn.execute("INSERT INTO goals (user_id, title, started_on, target_date) VALUES (?, ?, ?, ?)",
                       (viewer, f'Goal {g}', (today - timedelta(days=30)).isoformat(),
                        (today + timedelta(days=60)).isoformat())).lastrowid
    for m in range(3):
        conn.execute('INSERT INTO goal_milestones (goal_id, user_id, title, position, completed_on) VALUES (?, ?, ?, ?, ?)',
                     (gid, viewer, f'M{m}', m, today.isoformat() if m == 0 else None))
    for t in range(3):
        conn.execute('INSERT INTO tasks (user_id, goal_id, title, position) VALUES (?, ?, ?, ?)', (viewer, gid, f'T{t}', t))
    if g % 2 == 0:
        for h in habit_ids:
            conn.execute('INSERT INTO goal_habits (goal_id, habit_id) VALUES (?, ?)', (gid, h))
for r in range(10):
    rid = conn.execute("INSERT INTO routines (user_id, name) VALUES (?, ?)", (viewer, f'Routine {r}')).lastrowid
    for p, e in enumerate(ex):
        conn.execute('INSERT INTO routine_exercises (routine_id, exercise_id, position, target_sets, target_reps) '
                     'VALUES (?, ?, ?, 3, 8)', (rid, e, p))
topic = conn.execute("INSERT INTO learning_topics (user_id, name) VALUES (?, 'Topic')", (viewer,)).lastrowid
for p in range(5):
    pid = conn.execute("INSERT INTO study_plans (user_id, title, subject, start_date, end_date, hours_per_week) "
                       "VALUES (?, ?, 'x', ?, ?, 5)", (viewer, f'Plan {p}', (today - timedelta(days=10)).isoformat(),
                                                    (today + timedelta(days=50)).isoformat())).lastrowid
    for w in range(1, 9):
        for pos in range(4):
            conn.execute('INSERT INTO study_plan_items (plan_id, user_id, week, position, topic_id, title, minutes) '
                         'VALUES (?, ?, ?, ?, ?, ?, 60)', (pid, viewer, w, pos, topic, f'Item {w}.{pos}'))
for d in range(200):
    conn.execute("INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, 'Daily Checklist')",
                 (viewer, (today - timedelta(days=d)).isoformat()))
conn.commit()
conn.close()

# Count every statement each request runs.
counter = {'n': 0}
real = A.get_db_connection
def counted():
    c = real()
    c.set_trace_callback(lambda _sql: counter.__setitem__('n', counter['n'] + 1))
    return c
A.get_db_connection = counted
import importlib
for mod in ('goals_api', 'training_api', 'learning_api'):
    m = importlib.import_module(mod)
    m._get_db = counted

client = A.app.test_client()
with client.session_transaction() as s:
    s['user_id'] = viewer
    s['username'] = 'viewer'
    s['is_admin'] = False

def measure(url, runs=5):
    times = []
    for _ in range(runs):
        counter['n'] = 0
        t = time.perf_counter()
        r = client.get(url)
        times.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, (url, r.status_code, r.data[:200])
    return counter['n'], statistics.median(times)

print(f'accounts={N}')
for url in ('/api/leaderboard/overall', '/api/leaderboard/monthly', '/api/goals/summary', '/api/goals',
            '/api/routines', '/api/learning/plans', '/api/home', '/api/gamification/summary'):
    q, ms = measure(url)
    print(f'{url:32s} queries={q:5d}  median={ms:8.1f} ms')
