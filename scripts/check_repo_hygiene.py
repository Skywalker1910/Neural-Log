"""Fail if real user data or a credential is tracked by git.

Neural Log stores training, nutrition, sleep, habits and daily activity, and
this repository is public. `.gitignore` keeps such files out of a careless
`git add .`, but it is advice, not enforcement: `git add -f` walks straight
past it, and a file committed before the rule existed stays tracked. Two
habit-settings files did exactly that until September 2026 (see
docs/security/SECURITY.md).

This turns the rule into a check that CI runs on every pull request:

  1. No tracked file may sit on a path where real data or secrets live:
     databases, backups, exports, per-user artifacts, env files, keys, the
     synthetic-account credential manifests.
  2. No tracked file may contain something shaped like a live credential:
     cloud keys, private keys, tokens, or a real-looking value assigned to
     SECRET_KEY / OPENAI_API_KEY / REGISTRATION_CODE.

Fixtures and docs that need a credential-shaped string can carry the marker
`hygiene: allow` on the same line.

Run it locally before pushing:

  python scripts/check_repo_hygiene.py
"""
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Paths that must never be tracked, as gitignore-style globs on the repo path.
FORBIDDEN_PATHS = [
    # Real per-user state, written by the running app.
    'artifacts/checklists/*', 'artifacts/paths/*', 'artifacts/checklist_items/*',
    # Databases, in every form SQLite and our backups leave them.
    '*.db', '*.db-wal', '*.db-shm', '*.db.*', '*.sqlite', '*.sqlite3',
    'backups/*', 'data/*.db*',
    # Exports are a user's whole history in one file.
    'exports/*.xlsx', 'exports/*.csv', '*.jsonl',
    # Configuration that holds secrets.
    '.env', '.env.*', '*/.env', 'deploy/bench/bench.env', 'deploy/known_hosts',
    '.aws/*', '.ops/*',
    # Keys and certificates.
    '*.pem', '*.key', '*.p12', '*.pfx', 'id_rsa*', 'id_ed25519*',
    # Credential manifests from scripts/synthetic_accounts.py.
    'synthetic-*.json', '*accounts.json', '*.backup.db',
]

#: Allowed despite matching a pattern above.
ALLOWED_PATHS = {'.env.example', 'exports/.gitkeep', 'deploy/lightsail.env.example',
                 'deploy/bench/bench.env.example'}

#: Content that looks like a live credential.
SECRET_PATTERNS = [
    ('OpenAI key', re.compile(r'\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}')),
    ('AWS access key', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('AWS secret', re.compile(r'aws_secret_access_key\s*[=:]\s*[A-Za-z0-9/+]{30,}', re.I)),
    ('private key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    ('GitHub token', re.compile(r'\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}')),
    ('Slack token', re.compile(r'\bxox[abposr]-[A-Za-z0-9-]{10,}')),
    ('app secret', re.compile(
        r'^\s*(?:export\s+)?(?:SECRET_KEY|OPENAI_API_KEY|REGISTRATION_CODE)\s*=\s*["\']?([A-Za-z0-9_\-]{12,})', re.M)),
]

#: Values that look like a secret but are documented placeholders.
PLACEHOLDERS = ('change-me', 'dev-only-insecure', 'example', 'placeholder', 'your-', 'xxxx', 'drill-only')

ALLOW_MARKER = 'hygiene: allow'


def tracked_files():
    out = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode('utf-8').split('\0') if p]


def forbidden_path(path):
    if path in ALLOWED_PATHS:
        return None
    name = path.rsplit('/', 1)[-1]
    for pattern in FORBIDDEN_PATHS:
        if fnmatch.fnmatch(path, pattern) or ('/' not in pattern and fnmatch.fnmatch(name, pattern)):
            return pattern
    return None


def secrets_in(text):
    found = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        for label, pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if match and not any(p in match.group(0).lower() for p in PLACEHOLDERS):
                found.append((line_no, label))
    return found


def check(paths, read=lambda p: (ROOT / p).read_bytes()):
    problems = []
    for path in paths:
        pattern = forbidden_path(path)
        if pattern:
            problems.append(f'{path}: tracked file matches forbidden path {pattern!r}')
            continue
        try:
            data = read(path)
        except (FileNotFoundError, IsADirectoryError):
            continue  # deleted in the working tree; the index still lists it
        if b'\0' in data[:8192] or len(data) > 5_000_000:
            continue  # binary or huge: images and the like
        for line_no, label in secrets_in(data.decode('utf-8', errors='replace')):
            problems.append(f'{path}:{line_no}: looks like a {label}')
    return problems


def main():
    problems = check(tracked_files())
    if problems:
        print('Real data or credentials are tracked by git:\n', file=sys.stderr)
        for problem in problems:
            print(f'  {problem}', file=sys.stderr)
        print('\nUntrack with `git rm --cached <path>` (the file stays on disk), rotate any '
              'credential that was pushed, and see docs/security/SECURITY.md. A deliberate fixture can '
              f'carry the marker "{ALLOW_MARKER}" on the same line.', file=sys.stderr)
        return 1
    print('repository hygiene: no tracked personal data or credentials')
    return 0


if __name__ == '__main__':
    sys.exit(main())
