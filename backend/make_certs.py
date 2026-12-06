"""Make our own certificate authority (CA) and a server certificate for MariaDB.

    python make_certs.py <folder>

Writes ca.pem, server-cert.pem and server-key.pem. The backend checks the
database's certificate against ca.pem, so a man in the middle can't
pretend to be the database. Run once by the "certs" service in
docker-compose.yml; it does nothing if the files already exist.
"""

import datetime
import ipaddress
import os
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

MYSQL_UID = 999   # the mysql user inside the MariaDB image


def name(common_name):
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Tabletop Characters"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def write_key(path, key):
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                       serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def main(folder):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "server-key.pem").exists():
        print("certificates already exist in", out)
        return

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_cert = (x509.CertificateBuilder()
               .subject_name(name("Tabletop Characters local CA"))
               .issuer_name(name("Tabletop Characters local CA"))
               .public_key(ca_key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(minutes=5))
               .not_valid_after(now + datetime.timedelta(days=825))
               .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
               .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                            content_commitment=False, key_encipherment=False,
                                            data_encipherment=False, key_agreement=False,
                                            encipher_only=False, decipher_only=False), critical=True)
               .sign(ca_key, hashes.SHA256()))

    key = ec.generate_private_key(ec.SECP256R1())
    # The names the backend and the tests use to reach the database
    alt_names = x509.SubjectAlternativeName([
        x509.DNSName("db"), x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ])
    cert = (x509.CertificateBuilder()
            .subject_name(name("db"))
            .issuer_name(ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(alt_names, critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))

    (out / "ca.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    (out / "server-cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    write_key(out / "server-key.pem", key)
    # The CA's private key is not kept: no one can sign another certificate with it later.

    os.chmod(out / "server-key.pem", 0o640)
    for f in ("ca.pem", "server-cert.pem", "server-key.pem"):
        try:
            os.chown(out / f, MYSQL_UID, MYSQL_UID)   # only works as root, e.g. in Docker
        except PermissionError:
            pass
    print("wrote ca.pem, server-cert.pem and server-key.pem to", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "certs")
