"""The guard that keeps real user data and credentials out of a public repo."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import check_repo_hygiene as hygiene  # noqa: E402


def run(files):
    return hygiene.check(list(files), read=lambda path: files[path].encode())


def test_current_tree_is_clean():
    assert hygiene.check(hygiene.tracked_files()) == []


@pytest.mark.parametrize('path', [
    'artifacts/paths/Someone.json', 'artifacts/checklist_items/Someone.json',
    'artifacts/checklists/1_2026-12-01.jsonl', 'neural_log.db', 'neural_log.db-wal',
    'neural_log.db.pre-r6-20260915.bak', 'backups/nightly.db.gz', 'exports/me.xlsx',
    '.env', '.env.production', 'deploy/bench/bench.env', 'deploy/known_hosts',
    'server.pem', '.ops/bench/accounts.json', 'synthetic-may2026.json',
])
def test_data_and_secret_paths_are_refused(path):
    assert run({path: '{}'})


@pytest.mark.parametrize('path', ['.env.example', 'exports/.gitkeep',
                                  'deploy/bench/bench.env.example', 'artifacts/icons/sun.svg'])
def test_templates_and_art_are_allowed(path):
    assert run({path: 'SECRET_KEY=\n'}) == []


@pytest.mark.parametrize('line', [
    'OPENAI_API_KEY=sk-proj-' + 'a' * 40,
    'key = "AKIA' + 'ABCDEFGHIJKLMNOP"',
    '-----BEGIN OPENSSH ' + 'PRIVATE KEY-----',
    'token: ghp_' + 'b' * 36,
    'SECRET_KEY=' + 'Zq8vR2mN4pL7tY1wX5cB9dF3',
])
def test_credentials_in_content_are_refused(line):
    problems = run({'notes.md': f'intro\n{line}\n'})
    assert problems and all(p.startswith('notes.md:2: looks like a ') for p in problems)


@pytest.mark.parametrize('line', [
    'SECRET_KEY=change-me-to-a-random-value', 'SECRET_KEY=', 'REGISTRATION_CODE=',
    "app.config['SECRET_KEY'] = resolve_secret_key()",
    'SECRET_KEY=' + 'Zq8vR2mN4pL7tY1wX5cB9dF3  # hygiene: allow',
])
def test_placeholders_and_marked_fixtures_pass(line):
    assert run({'notes.md': line}) == []
