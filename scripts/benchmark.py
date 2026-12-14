"""How many people can Neural Log hold? Measure it instead of guessing.

Two commands:

  load   Drives the running app over HTTP with N concurrent virtual users and
         ramps N up until it breaks: login throughput, concurrent reads,
         concurrent writes and a realistic mix. Reports requests/second,
         p50/p95/p99 latency and errors at each level, and the highest level
         that stayed inside the latency budget.

  scale  Grows the number of *registered* accounts in a scratch database by
         cloning the synthetic accounts' data, so `load` can then be re-run to
         see how the heavy pages (leaderboard, admin user list, home) behave at
         100, 1 000 or 10 000 accounts. Refuses to touch a production database.

Signed-cookie sessions mean "users logged in at once" costs nothing on the
server: a session is a cookie, not a row. What is actually limited is requests
in flight, so that is what `load` measures. Password hashing is deliberately
slow, which makes login the most CPU-hungry request in the app, so it gets its
own scenario.

Stdlib only, so it runs from a laptop, a CI box or inside the app container
without installing anything.

Examples:

  python scripts/benchmark.py load --base-url http://127.0.0.1:8000 \\
      --manifest .ops/synthetic-local.json --scenario all --out .ops/bench.json

  python scripts/benchmark.py scale --database .ops/bench/data/neural_log.db \\
      --template-prefix synthetic_bench_ --total 1000
"""
import argparse
import http.cookiejar
import json
import os
import random
import ssl
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DEFAULT_LEVELS = '1,2,5,10,20,35,50,75,100'
SCENARIOS = ('login', 'read', 'write', 'mixed')

#: What one screen of the SPA asks for, roughly. Weighted by how often each is
#: opened: Today and Home on every visit, the rest now and then.
READS = [
    ('/api/current-user', 3), ('/api/home', 4), ('/api/days/{today}', 3),
    ('/api/nutrition/{today}', 2), ('/api/training', 1), ('/api/learning', 1),
    ('/api/goals/summary', 1), ('/api/leaderboard/overall', 1), ('/api/leaderboard/monthly', 1),
    ('/api/gamification/summary', 1), ('/api/stats', 1),
]


class Client:
    """One browser: a cookie jar, the CSRF dance and a timer around each call."""

    #: Set by --insecure: accept a self-signed certificate (a local Caddy with
    #: `tls internal`). Production cookies are Secure, so a local replica has to
    #: speak HTTPS for login to work at all.
    ssl_context = None

    def __init__(self, base_url, timeout):
        self.base = base_url.rstrip('/')
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar),
                                                  urllib.request.HTTPSHandler(context=Client.ssl_context))

    def csrf(self):
        return next((c.value for c in self.jar if c.name == 'csrf_token'), '')

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header('Accept', 'application/json')
        if data is not None:
            request.add_header('Content-Type', 'application/json')
        if method not in ('GET', 'HEAD'):
            request.add_header('X-CSRF-Token', self.csrf())
        started = time.perf_counter()
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            payload, status = error.read(), error.code
        except Exception as error:  # timeouts, resets: the server did not answer
            return time.perf_counter() - started, 0, str(error)[:80]
        return time.perf_counter() - started, status, payload

    def login(self, username, password):
        self.call('GET', '/login')  # issues the csrf cookie
        return self.call('POST', '/login', {'username': username, 'password': password})


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples = defaultdict(list)
        self.statuses = defaultdict(lambda: defaultdict(int))
        self.errors = defaultdict(int)

    def add(self, label, elapsed, status, detail=None):
        with self.lock:
            self.samples[label].append(elapsed)
            self.statuses[label][status] += 1
            if status == 0:
                self.errors[f'{label}: {detail}'] += 1


def percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))]


def summarise(recorder, seconds):
    every = [v for values in recorder.samples.values() for v in values]
    codes = defaultdict(int)
    for statuses in recorder.statuses.values():
        for code, count in statuses.items():
            codes[code] += count
    total = sum(codes.values())
    failed = sum(count for code, count in codes.items() if code == 0 or code >= 500)
    # 4xx other than 429 means the benchmark sent something wrong, not that the
    # server is struggling - reported separately so it cannot pass for load.
    client_errors = sum(count for code, count in codes.items() if 400 <= code < 500 and code != 429)
    rate_limited = codes.get(429, 0)

    def ms(value):
        return None if value is None else round(value * 1000, 1)

    return {
        'requests': total,
        'rps': round(total / seconds, 1) if seconds else 0,
        'p50_ms': ms(percentile(every, 50)), 'p95_ms': ms(percentile(every, 95)),
        'p99_ms': ms(percentile(every, 99)), 'max_ms': ms(max(every) if every else None),
        'error_pct': round(100 * failed / total, 2) if total else 0,
        'rate_limited': rate_limited,
        'client_errors': client_errors,
        'status_codes': {str(k): v for k, v in sorted(codes.items())},
        'network_errors': dict(recorder.errors),
        'endpoints': {label: {'n': len(v), 'p50_ms': ms(percentile(v, 50)), 'p95_ms': ms(percentile(v, 95)),
                              'status_codes': {str(k): c for k, c in sorted(recorder.statuses[label].items())}}
                      for label, v in sorted(recorder.samples.items())},
    }


class Sampler(threading.Thread):
    """`docker stats` for the app container every couple of seconds, if asked."""

    def __init__(self, container):
        super().__init__(daemon=True)
        self.container, self.stop, self.rows = container, threading.Event(), []

    def run(self):
        while not self.stop.is_set():
            try:
                out = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{.CPUPerc}}|{{.MemUsage}}', self.container],
                                     capture_output=True, text=True, timeout=10).stdout.strip()
                cpu, mem = out.split('|')
                self.rows.append((float(cpu.rstrip('%')), mem.split('/')[0].strip()))
            except Exception:
                pass
            self.stop.wait(2)

    def report(self):
        if not self.rows:
            return None
        return {'cpu_peak_pct': max(r[0] for r in self.rows), 'mem_last': self.rows[-1][1],
                'mem_samples': [r[1] for r in self.rows][-5:]}


def worker(scenario, account, args, recorder, deadline, foods, rng):
    client = Client(args.base_url, args.timeout)
    today = date.today().isoformat()
    if scenario == 'login':
        while time.monotonic() < deadline:
            client.jar.clear()
            elapsed, status, body = client.login(account['username'], account['password'])
            recorder.add('POST /login', elapsed, status, body)
        return
    elapsed, status, body = client.login(account['username'], account['password'])
    if status != 200:
        recorder.add('POST /login', elapsed, status, body)
        return
    paths = [p for p, w in READS for _ in range(w)]
    while time.monotonic() < deadline:
        write = scenario == 'write' or (scenario == 'mixed' and rng.random() < args.write_share)
        if write:
            kind = rng.randrange(3)
            if kind == 0 and foods:
                label, call = 'POST /api/nutrition/entries', ('POST', f'/api/nutrition/{today}/entries',
                                                              {'food_id': rng.choice(foods), 'grams': rng.randint(50, 300), 'meal': 'snack'})
            elif kind == 1:
                label, call = 'PUT /api/lifestyle', ('PUT', f'/api/lifestyle/{today}',
                                                     {'steps': rng.randint(2000, 15000), 'water_ml': rng.randrange(1000, 3500, 100), 'mood': rng.randint(1, 5)})
            else:
                label, call = 'PUT /api/days', ('PUT', f'/api/days/{today}', {'responses': {}, 'notes': 'benchmark'})
        else:
            path = rng.choice(paths).format(today=today)
            label, call = 'GET ' + path.replace(today, '{date}'), ('GET', path, None)
        elapsed, status, body = client.call(*call)
        recorder.add(label, elapsed, status, body)
        if args.think:
            time.sleep(rng.uniform(0, args.think * 2))


def food_ids(args, accounts):
    """Foods every account may log: what two accounts both see is the shared
    catalogue, since each also sees its own recipes and nobody else's."""
    seen = []
    for account in (accounts[0], accounts[-1]):
        client = Client(args.base_url, args.timeout)
        client.login(account['username'], account['password'])
        try:
            seen.append({item['id'] for item in json.loads(client.call('GET', '/api/foods?limit=200')[2])['foods']})
        except Exception:
            return []
    return sorted(set.intersection(*seen))[:50] if len(accounts) > 1 else []


def run_level(scenario, level, accounts, args, foods):
    recorder = Recorder()
    deadline = time.monotonic() + args.duration
    threads = [threading.Thread(target=worker, daemon=True,
                                args=(scenario, accounts[i % len(accounts)], args, recorder, deadline, foods, random.Random(i)))
               for i in range(level)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(args.duration + args.timeout + 5)
    return summarise(recorder, time.monotonic() - started)


def command_load(args):
    manifest = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
    accounts = manifest['accounts'] if isinstance(manifest, dict) else manifest
    if not accounts:
        sys.exit('The manifest lists no accounts.')
    if args.production_ok is False and not any(h in args.base_url for h in ('127.0.0.1', 'localhost')):
        sys.exit('Refusing to load-test a non-local URL without --i-understand-this-is-live. '
                 'A ramp to 100 users will slow the site down for real people while it runs.')
    if args.insecure:
        Client.ssl_context = ssl._create_unverified_context()
    levels = [int(x) for x in args.levels.split(',')]
    scenarios = SCENARIOS if args.scenario == 'all' else (args.scenario,)
    foods = food_ids(args, accounts)
    results = {'base_url': args.base_url, 'started_at': datetime.now(timezone.utc).isoformat(),
               'duration_s': args.duration, 'think_s': args.think, 'budget_p95_ms': args.budget_ms,
               'accounts': len(accounts), 'scenarios': {}}
    for scenario in scenarios:
        rows, capacity = [], None
        print(f'\n== {scenario}', flush=True)
        print(f"{'users':>6} {'rps':>8} {'p50':>8} {'p95':>8} {'p99':>8} {'err%':>6}  memory", flush=True)
        for level in levels:
            sampler = Sampler(args.container) if args.container else None
            if sampler:
                sampler.start()
            row = run_level(scenario, level, accounts, args, foods)
            if sampler:
                sampler.stop.set()
                sampler.join(5)
                row['container'] = sampler.report()
            row['users'] = level
            rows.append(row)
            mem = (row.get('container') or {}).get('mem_last', '')
            print(f"{level:>6} {row['rps']:>8} {row['p50_ms'] or 0:>8} {row['p95_ms'] or 0:>8} {row['p99_ms'] or 0:>8} {row['error_pct']:>6}  {mem}", flush=True)
            if row['client_errors']:
                print(f"   warning: {row['client_errors']} client errors (4xx) - check the endpoints in --out", flush=True)
            healthy = row['error_pct'] < 1 and (row['p95_ms'] or 0) <= args.budget_ms
            if healthy:
                capacity = level
            if row['error_pct'] >= 5 or (row['p95_ms'] or 0) > args.budget_ms * 4:
                print('   stopping the ramp: past breaking point', flush=True)
                break
            time.sleep(args.cooldown)
        results['scenarios'][scenario] = {'levels': rows, 'max_users_within_budget': capacity,
                                          'peak_rps': max(r['rps'] for r in rows)}
    print('\n== capacity (p95 within budget, <1% errors)')
    for scenario, data in results['scenarios'].items():
        print(f"  {scenario:<6} {data['max_users_within_budget']} concurrent users, peak {data['peak_rps']} req/s")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(results, indent=2), encoding='utf-8')
        print(f'\nFull results: {args.out}')


# --- scale: more registered accounts ----------------------------------------

def command_scale(args):
    database = Path(args.database).resolve()
    if os.environ.get('NEURAL_LOG_ENV') == 'production' or str(database).startswith('/srv/') or database.as_posix().startswith('/data/'):
        sys.exit('scale clones rows wholesale and is for scratch databases only, never production.')
    conn = sqlite3.connect(database, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    templates = [r['id'] for r in conn.execute('SELECT id FROM users WHERE is_synthetic=1 AND username LIKE ? AND username NOT LIKE \'synthetic_scale_%\' ORDER BY id', (args.template_prefix + '%',))]
    if not templates:
        sys.exit(f'No synthetic accounts named {args.template_prefix}* to clone; run synthetic_accounts.py first.')
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master m WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'users' "
        "AND EXISTS (SELECT 1 FROM pragma_table_info(m.name) WHERE name='user_id')")]
    columns = {t: [r['name'] for r in conn.execute(f'PRAGMA table_info({t})') if not (r['pk'] and r['type'].upper() == 'INTEGER')]
               for t in tables}
    have = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    template_hash = conn.execute('SELECT password_hash FROM users WHERE id=?', (templates[0],)).fetchone()[0]
    started, made = time.perf_counter(), 0
    for n in range(have, args.total):
        source = templates[n % len(templates)]
        with conn:
            uid = conn.execute('INSERT INTO users (username, password_hash, email, is_admin, is_active, is_synthetic, leaderboard_opt_out) '
                               'VALUES (?, ?, ?, 0, 1, 1, ?)',
                               (f'synthetic_scale_{n:06d}', template_hash, f'synthetic_scale_{n:06d}@example.invalid',
                                0 if args.on_leaderboard else 1)).lastrowid
            for table in tables:
                cols = [c for c in columns[table] if c != 'user_id']
                if not cols:
                    continue
                listed = ', '.join(cols)
                try:
                    conn.execute(f'INSERT INTO {table} (user_id, {listed}) SELECT ?, {listed} FROM {table} WHERE user_id=?', (uid, source))
                except sqlite3.IntegrityError:
                    pass  # a globally unique column; that table simply is not cloned
        made += 1
        if made % 500 == 0:
            print(f'  {have + made} accounts', flush=True)
    conn.close()
    size = database.stat().st_size + (database.with_name(database.name + '-wal').stat().st_size
                                      if database.with_name(database.name + '-wal').exists() else 0)
    print(json.dumps({'accounts': max(have, args.total), 'added': made, 'seconds': round(time.perf_counter() - started, 1),
                      'database_mb': round(size / 1e6, 1), 'mb_per_account': round(size / 1e6 / max(have, args.total), 3)}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    load = sub.add_parser('load', help='concurrent HTTP load ramp')
    load.add_argument('--base-url', required=True)
    load.add_argument('--manifest', required=True, help='credentials JSON written by synthetic_accounts.py')
    load.add_argument('--scenario', choices=SCENARIOS + ('all',), default='all')
    load.add_argument('--levels', default=DEFAULT_LEVELS, help='comma-separated concurrent-user counts')
    load.add_argument('--duration', type=int, default=20, help='seconds per level')
    load.add_argument('--think', type=float, default=0.0, help='mean pause between a user\'s requests; 0 = flat out')
    load.add_argument('--write-share', type=float, default=0.2, help='fraction of writes in the mixed scenario')
    load.add_argument('--budget-ms', type=float, default=1000, help='p95 that still counts as usable')
    load.add_argument('--timeout', type=float, default=30)
    load.add_argument('--cooldown', type=float, default=3)
    load.add_argument('--container', help='docker container to sample CPU/memory from')
    load.add_argument('--out')
    load.add_argument('--insecure', action='store_true', help='accept a self-signed certificate (local replica only)')
    load.add_argument('--i-understand-this-is-live', dest='production_ok', action='store_true', default=False)
    scale = sub.add_parser('scale', help='grow the registered-account count in a scratch database')
    scale.add_argument('--database', required=True)
    scale.add_argument('--template-prefix', default='synthetic_')
    scale.add_argument('--total', type=int, required=True)
    scale.add_argument('--on-leaderboard', action='store_true', help='make the clones visible on the leaderboard (worst case)')
    args = parser.parse_args()
    command_load(args) if args.command == 'load' else command_scale(args)


if __name__ == '__main__':
    main()
