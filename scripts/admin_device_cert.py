"""Make the admin center's device certificate, on the device that will use it.

    python scripts/admin_device_cert.py [--label "Home laptop"] [--out ~/.neurallog-admin]

Writes, under --out (default ~/.neurallog-admin):

    ca.key           the admin CA's private key. Stays here; never copy it anywhere.
    ca.crt           the admin CA certificate. Public: goes to the server as
                     /srv/neurallog/admin-ca.crt, where Caddy trusts it.
    device.p12       the device's key and certificate, passphrase-protected, to
                     import into this device's certificate store - then delete it.
    device.crt       the device certificate alone (public), for reference.

and prints the device certificate's SHA-256 fingerprint: the value
`python -m admin.cli create --device` takes. Every file but ca.key and the .p12
is public; the fingerprint is not a secret either.

Why a certificate, not a MAC address or a browser fingerprint: a web server
never sees a MAC address (it does not leave the local network), and browser
fingerprints are guesses that change with an update. A client certificate is
checked by the TLS handshake itself, before any page loads, and with its key in
the TPM it cannot be copied off the machine. On Windows import it with:

    certutil -user -csp "Microsoft Platform Crypto Provider" -importPFX My device.p12

(the TPM holds the key; falls back with an error on machines without one) or,
without a TPM, with the key marked non-exportable:

    certutil -user -importPFX My device.p12 NoExport

Re-running makes a new device certificate under the same CA (the CA is reused
if ca.key exists). Enroll the new fingerprint with `admin.cli enroll-device`.
"""
import argparse
import datetime
import getpass
import os
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_YEARS = 10
DEVICE_YEARS = 2


def _write_private(path, data):
    path.write_bytes(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _name(common_name):
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Neural Log Admin'),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def load_or_make_ca(out):
    key_path, cert_path = out / 'ca.key', out / 'ca.crt'
    if key_path.exists() and cert_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        return key, x509.load_pem_x509_certificate(cert_path.read_bytes())
    key = ec.generate_private_key(ec.SECP384R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(_name('Neural Log Admin CA')).issuer_name(_name('Neural Log Admin CA'))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365 * CA_YEARS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA384()))
    _write_private(key_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def make_device(ca_key, ca_cert, label):
    # RSA 2048: the key type every TPM's crypto provider accepts on import.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(_name(f'Neural Log admin device: {label}')).issuer_name(ca_cert.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365 * DEVICE_YEARS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return key, cert


def fingerprint(cert):
    """SHA-256 of the DER certificate in lower-case hex - what Caddy reports."""
    return cert.fingerprint(hashes.SHA256()).hex()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--label', default='Admin device', help='a name for this device')
    parser.add_argument('--out', default=str(Path.home() / '.neurallog-admin'))
    args = parser.parse_args(argv)

    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    ca_key, ca_cert = load_or_make_ca(out)
    key, cert = make_device(ca_key, ca_cert, args.label)

    passphrase = os.environ.get('NEURAL_LOG_P12_PASSPHRASE') or getpass.getpass(
        'Passphrase for device.p12 (asked again when importing it): ')
    if len(passphrase) < 8:
        sys.exit('Use a passphrase of at least 8 characters.')
    bundle = pkcs12.serialize_key_and_certificates(
        name=f'Neural Log admin: {args.label}'.encode(), key=key, cert=cert, cas=[ca_cert],
        encryption_algorithm=(serialization.PrivateFormat.PKCS12.encryption_builder()
                              .kdf_rounds(50000)
                              .key_cert_algorithm(pkcs12.PBES.PBESv2SHA256AndAES256CBC)
                              .hmac_hash(hashes.SHA256()).build(passphrase.encode())))
    _write_private(out / 'device.p12', bundle)
    (out / 'device.crt').write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    print(f'\nWritten to {out}')
    print(f'  ca.crt      -> copy to the server as /srv/neurallog/admin-ca.crt')
    print(f'  device.p12  -> import into this device, then delete it')
    print(f'\nDevice fingerprint (for admin.cli --device):\n  {fingerprint(cert)}\n')
    print('Import on Windows (TPM-held key):')
    print(f'  certutil -user -csp "Microsoft Platform Crypto Provider" -importPFX My "{out / "device.p12"}"')
    print('or, without a TPM, non-exportable:')
    print(f'  certutil -user -importPFX My "{out / "device.p12"}" NoExport')


if __name__ == '__main__':
    main()
