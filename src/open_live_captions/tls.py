"""TLS for the web server."""

from __future__ import annotations

import hashlib
import ipaddress
import ssl
import subprocess
import tempfile
from pathlib import Path


class TlsError(Exception):
    """The certificate could not be created or loaded."""


def load_certificate(cert: Path, key: Path | None = None) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert, key)
    except (OSError, ssl.SSLError) as exc:
        raise TlsError(f"cannot load the certificate: {exc}") from exc
    return context


def self_signed(names: list[str]) -> tuple[ssl.SSLContext, str]:
    """Create a certificate for ``names`` and return it with its fingerprint.

    The private key only exists on disk while it is being loaded.
    """
    with tempfile.TemporaryDirectory() as directory:
        cert, key = Path(directory, "cert.pem"), Path(directory, "key.pem")
        command = [
            *("openssl", "req", "-x509", "-nodes", "-days", "30"),
            *("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1"),
            *("-keyout", str(key), "-out", str(cert)),
            *("-subj", "/CN=Open Live Captions"),
            *("-addext", "subjectAltName=" + ",".join(map(_alt_name, names))),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except FileNotFoundError as exc:
            raise TlsError("--https needs the openssl command") from exc
        except subprocess.CalledProcessError as exc:
            raise TlsError(f"openssl failed: {exc.stderr.strip()}") from exc
        der = ssl.PEM_cert_to_DER_cert(cert.read_text())
        fingerprint = hashlib.sha256(der).digest().hex(":").upper()
        return load_certificate(cert, key), fingerprint


def _alt_name(name: str) -> str:
    try:
        return f"IP:{ipaddress.ip_address(name)}"
    except ValueError:
        return f"DNS:{name}"
