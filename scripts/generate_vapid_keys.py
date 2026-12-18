"""Create the VAPID key pair Pulse's Web Push needs, straight into a file.

    python scripts/generate_vapid_keys.py .env --subject mailto:you@example.com

Appends three lines to the file you name (creating it if needed):

    PULSE_VAPID_PUBLIC_KEY=...   the key browsers subscribe with; public by design
    PULSE_VAPID_PRIVATE_KEY=...  signs every push; never leaves the server
    PULSE_VAPID_SUBJECT=...      how a push service can contact the owner

The private key is never printed, so it cannot end up in a terminal log, a
screen share or a chat. Only the file holds it. Run it once, on the box, into
the `.env` docker compose reads, then restart the app.

Changing the keys later invalidates every existing subscription (each device
has to turn push on again), so the script refuses to write into a file that
already has keys unless you pass --force.
"""
import argparse
import base64
import os
import sys
from pathlib import Path


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def generate():
    """(public, private) as base64url: the uncompressed P-256 point and the raw scalar."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, 'big')
    public = key.public_key().public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    return _b64url(public), _b64url(private)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('path', help='file to append the keys to, e.g. .env')
    parser.add_argument('--subject', required=True,
                        help='mailto:you@example.com or https://your-site, sent to push services')
    parser.add_argument('--force', action='store_true', help='write even if the file already has VAPID keys')
    args = parser.parse_args(argv)

    if not args.subject.startswith(('mailto:', 'https://')):
        parser.error('--subject must start with mailto: or https://')

    path = Path(args.path)
    existing = path.read_text(encoding='utf-8') if path.exists() else ''
    if 'PULSE_VAPID_PRIVATE_KEY=' in existing and not args.force:
        print(f'{path} already has PULSE_VAPID_PRIVATE_KEY. Nothing written (use --force to replace; '
              'every device would then have to turn push on again).', file=sys.stderr)
        return 1

    public, private = generate()
    lines = [line for line in existing.splitlines() if not line.startswith('PULSE_VAPID_')]
    lines += [f'PULSE_VAPID_PUBLIC_KEY={public}', f'PULSE_VAPID_PRIVATE_KEY={private}',
              f'PULSE_VAPID_SUBJECT={args.subject}']
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass

    print(f'Wrote PULSE_VAPID_PUBLIC_KEY, PULSE_VAPID_PRIVATE_KEY and PULSE_VAPID_SUBJECT to {path}.')
    print(f'Public key: {public}')
    print('The private key is only in that file. Restart the app to turn push on.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
