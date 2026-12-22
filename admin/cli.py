"""Admin accounts, managed from a shell on the server - never over HTTP.

    python -m admin.cli create --username NAME --email ADDRESS --device FINGERPRINT [--label "My laptop"]
    python -m admin.cli list
    python -m admin.cli enroll-device --username NAME --device FINGERPRINT [--label ...]
    python -m admin.cli reset-totp --username NAME
    python -m admin.cli set-password --username NAME
    python -m admin.cli set-email --username NAME --email ADDRESS
    python -m admin.cli disable --username NAME
    python -m admin.cli enable --username NAME
    python -m admin.cli end-sessions --username NAME

In production run it inside the admin container:
`sudo docker compose exec admin python -m admin.cli ...`. SSH, guarded by
Lightsail's short-lived certificates, is the break-glass: losing the device or
the authenticator is recovered here.

Passwords are read from the terminal without echo (or NEURAL_LOG_ADMIN_PASSWORD,
for tests and scripts). The TOTP secret is printed once, with an otpauth:// URI
to paste or turn into a QR code; it is stored only encrypted.
"""
import argparse
import getpass
import os
import sys

from admin import auth


def _connection():
    import app as core
    return core.get_db_connection()


def _password(prompt_twice=True):
    supplied = os.environ.get('NEURAL_LOG_ADMIN_PASSWORD')
    if supplied:
        password = supplied
    else:
        password = getpass.getpass('Password: ')
        if prompt_twice and getpass.getpass('Again: ') != password:
            sys.exit('The passwords did not match.')
    problem = auth.password_problem(password)
    if problem:
        sys.exit(problem)
    return password


def _fingerprint(raw):
    value = auth.normalise_fingerprint(raw)
    if not value:
        sys.exit('The device fingerprint must be a SHA-256 in hex (64 characters, colons allowed). '
                 'scripts/admin_device_cert.py prints it.')
    return value


def _admin(conn, username):
    row = conn.execute('SELECT * FROM admins WHERE username = ?', (username,)).fetchone()
    if row is None:
        sys.exit(f'No admin called {username!r}.')
    return row


def _show_totp(secret, username):
    print()
    print('Add this to your authenticator app now. It is not shown again.')
    print(f'  Secret: {secret}')
    print(f'  URI:    {auth.totp_uri(secret, username)}')
    print()


def _end_sessions(conn, admin_id):
    return conn.execute('UPDATE admin_sessions SET revoked_at = ? WHERE admin_id = ? AND revoked_at IS NULL',
                        (auth.stamp(auth.now()), admin_id)).rowcount


def create(args):
    username = args.username.strip()
    if not username or len(username) > 64:
        sys.exit('Give a username of 1-64 characters.')
    device = _fingerprint(args.device)
    password = _password()
    secret = auth.new_totp_secret()
    conn = _connection()
    try:
        if conn.execute('SELECT 1 FROM admins WHERE username = ?', (username,)).fetchone():
            sys.exit(f'An admin called {username!r} already exists.')
        conn.execute('INSERT INTO admins (username, password_hash, totp_secret, email, device_fingerprint, '
                     'device_label, device_enrolled_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (username, auth.hash_password(password), auth.seal(secret), args.email,
                      device, args.label, auth.stamp(auth.now())))
        conn.commit()
    finally:
        conn.close()
    print(f'Admin {username!r} created, enrolled to device ...{device[-8:]}.')
    _show_totp(secret, username)


def list_admins(args):
    conn = _connection()
    try:
        rows = conn.execute('SELECT * FROM admins ORDER BY id').fetchall()
    finally:
        conn.close()
    if not rows:
        print('No admins yet. Create one with: python -m admin.cli create ...')
    for row in rows:
        state = 'disabled' if row['disabled_at'] else 'enabled'
        device = f"...{row['device_fingerprint'][-8:]}" if row['device_fingerprint'] else 'none'
        print(f"{row['id']:>3}  {row['username']:<20} {state:<9} device {device:<12} "
              f"{row['device_label'] or ''}  last sign-in {row['last_login_at'] or 'never'}")


def enroll_device(args):
    device = _fingerprint(args.device)
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET device_fingerprint = ?, device_label = COALESCE(?, device_label), '
                     'device_enrolled_at = ? WHERE id = ?', (device, args.label, auth.stamp(auth.now()), admin['id']))
        ended = _end_sessions(conn, admin['id'])
        conn.commit()
    finally:
        conn.close()
    print(f'{args.username} is now enrolled to device ...{device[-8:]}; {ended} session(s) ended.')


def reset_totp(args):
    secret = auth.new_totp_secret()
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET totp_secret = ?, totp_last_counter = 0 WHERE id = ?',
                     (auth.seal(secret), admin['id']))
        _end_sessions(conn, admin['id'])
        conn.commit()
    finally:
        conn.close()
    print(f'New authenticator secret for {args.username}; every session ended.')
    _show_totp(secret, args.username)


def set_password(args):
    password = _password()
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET password_hash = ? WHERE id = ?', (auth.hash_password(password), admin['id']))
        _end_sessions(conn, admin['id'])
        conn.commit()
    finally:
        conn.close()
    print(f'Password changed for {args.username}; every session ended.')


def set_email(args):
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET email = ? WHERE id = ?', (args.email, admin['id']))
        conn.commit()
    finally:
        conn.close()
    print(f'Email for {args.username} set.')


def disable(args):
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET disabled_at = ? WHERE id = ?', (auth.stamp(auth.now()), admin['id']))
        _end_sessions(conn, admin['id'])
        conn.commit()
    finally:
        conn.close()
    print(f'{args.username} disabled; every session ended.')


def enable(args):
    conn = _connection()
    try:
        admin = _admin(conn, args.username)
        conn.execute('UPDATE admins SET disabled_at = NULL WHERE id = ?', (admin['id'],))
        conn.commit()
    finally:
        conn.close()
    print(f'{args.username} enabled.')


def end_sessions(args):
    conn = _connection()
    try:
        ended = _end_sessions(conn, _admin(conn, args.username)['id'])
        conn.commit()
    finally:
        conn.close()
    print(f'{ended} session(s) ended.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m admin.cli', description='Manage Neural Log admin accounts.')
    commands = parser.add_subparsers(dest='command', required=True)

    command = commands.add_parser('create', help='create an admin enrolled to one device')
    command.add_argument('--username', required=True)
    command.add_argument('--email', required=True)
    command.add_argument('--device', required=True, help="the device certificate's SHA-256 fingerprint")
    command.add_argument('--label', help='a name for the device, e.g. "Home laptop"')
    command.set_defaults(run=create)

    commands.add_parser('list', help='list admins').set_defaults(run=list_admins)

    command = commands.add_parser('enroll-device', help='move an admin to a new device')
    command.add_argument('--username', required=True)
    command.add_argument('--device', required=True)
    command.add_argument('--label')
    command.set_defaults(run=enroll_device)

    for name, run, help_text in (('reset-totp', reset_totp, 'issue a new authenticator secret'),
                                 ('set-password', set_password, 'change the password'),
                                 ('disable', disable, 'lock an admin out'),
                                 ('enable', enable, 'let a disabled admin back in'),
                                 ('end-sessions', end_sessions, 'sign an admin out everywhere')):
        command = commands.add_parser(name, help=help_text)
        command.add_argument('--username', required=True)
        command.set_defaults(run=run)

    command = commands.add_parser('set-email', help="change the admin's email address")
    command.add_argument('--username', required=True)
    command.add_argument('--email', required=True)
    command.set_defaults(run=set_email)

    args = parser.parse_args(argv)
    args.run(args)


if __name__ == '__main__':
    main()
