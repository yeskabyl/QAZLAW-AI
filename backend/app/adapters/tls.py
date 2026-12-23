"""Completes the certificate chain of a server that sends only its own certificate.

adilet.zan.kz leaves out the certificate of its issuer. Browsers and Windows then fetch it from the
address that the server's certificate names. OpenSSL does not, so on Linux the connection fails.

This module does what browsers do and never lowers the check: the completed chain has to end at a root
that certifi trusts, and every connection made with the returned context is verified in full again.
"""

import ipaddress
import re
import socket
import ssl
import time
import warnings
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import certifi
import httpx
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import AuthorityInformationAccessOID
from cryptography.x509.verification import PolicyBuilder, Store, VerificationError

_TIMEOUT_S = 20
_ISSUER_NOT_FOUND = 20  # OpenSSL's code for "unable to get local issuer certificate"
_LONGEST_CHAIN = 3
_MAX_CERTIFICATE_BYTES = 20_000
_PEM_BLOCK = re.compile(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.DOTALL)


def context_for(
    host: str, port: int = 443, roots: str | None = None, download: Callable[[str], bytes] | None = None
) -> ssl.SSLContext:
    """Settings for verified connections to ``host``. Blocks, so call it in a thread."""
    roots = roots or certifi.where()
    context = ssl.create_default_context(cafile=roots)
    try:
        with (
            socket.create_connection((host, port), timeout=_TIMEOUT_S) as raw,
            context.wrap_socket(raw, server_hostname=host),
        ):
            return context
    except ssl.SSLCertVerificationError as error:
        if error.verify_code != _ISSUER_NOT_FOUND:
            raise
    pem = ssl.get_server_certificate((host, port), timeout=_TIMEOUT_S)  # not verified yet
    server = x509.load_pem_x509_certificate(pem.encode())
    issuers = _issuers(server, download or _download)
    trusted = Store(_certificates(Path(roots).read_bytes()))
    try:
        PolicyBuilder().store(trusted).build_server_verifier(x509.DNSName(host)).verify(server, issuers)
    except VerificationError as error:
        raise ssl.SSLCertVerificationError(f"no trusted chain for {host}") from error
    for issuer in issuers:
        context.load_verify_locations(cadata=issuer.public_bytes(Encoding.DER))
    return context


def _certificates(pem: bytes) -> list[x509.Certificate]:
    """All that can be read. certifi has a root with a serial number that ``cryptography`` objects to."""
    found = []
    for block in _PEM_BLOCK.findall(pem):
        with suppress(ValueError), warnings.catch_warnings(action="ignore"):
            found.append(x509.load_pem_x509_certificate(block))
    return found


def _issuers(certificate: x509.Certificate, download: Callable[[str], bytes]) -> list[x509.Certificate]:
    found: list[x509.Certificate] = []
    while len(found) < _LONGEST_CHAIN and (address := _address_of_issuer(certificate)):
        data = download(address)
        is_text = data.lstrip().startswith(b"-----BEGIN")
        certificate = (x509.load_pem_x509_certificate if is_text else x509.load_der_x509_certificate)(data)
        found.append(certificate)
    return found


def _address_of_issuer(certificate: x509.Certificate) -> str | None:
    try:
        access = certificate.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
    except x509.ExtensionNotFound:
        return None
    for entry in access:
        location = entry.access_location
        if entry.access_method == AuthorityInformationAccessOID.CA_ISSUERS and isinstance(
            location, x509.UniformResourceIdentifier
        ):
            return location.value
    return None


def _download(address: str) -> bytes:
    """The address comes from a certificate that nobody has verified yet. So it may lead to a small file on
    the public internet, and not to a service in our own network."""
    parts = urlsplit(address)
    if parts.scheme != "http" or not _is_public(parts.hostname or ""):
        raise ssl.SSLCertVerificationError(f"unusual address of an issuer's certificate: {address}")
    data, end = b"", time.monotonic() + _TIMEOUT_S
    # Always plain HTTP: the certificate carries its own signature.
    with httpx.stream("GET", address, timeout=_TIMEOUT_S, follow_redirects=False) as answer:
        for part in answer.iter_bytes():
            data += part
            if len(data) > _MAX_CERTIFICATE_BYTES or time.monotonic() > end:
                raise ssl.SSLCertVerificationError(f"{address} does not end")
    if answer.status_code != httpx.codes.OK:
        raise ssl.SSLCertVerificationError(f"no certificate at {address}")
    return data


def _is_public(host: str) -> bool:
    return all(ipaddress.ip_address(item[4][0]).is_global for item in socket.getaddrinfo(host, 80))
