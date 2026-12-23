"""The chain completion, against a local server that sends only its own certificate, like adilet.zan.kz."""

import datetime
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtendedKeyUsageOID, NameOID

from app.adapters import tls
from app.adapters.tls import _certificates, _download, context_for

ISSUER_ADDRESS = "http://issuer.invalid/ca.crt"


@dataclass(frozen=True)
class Signed:
    certificate: x509.Certificate
    key: ec.EllipticCurvePrivateKey

    @property
    def der(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.DER)

    @property
    def pem(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.PEM)


def sign(name: str, issuer: Signed | None, host: str | None = None) -> Signed:
    """A certificate authority, or the certificate of a server if ``host`` is given."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    signer = issuer.key if issuer else key
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer.certificate.subject if issuer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=host is None, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False
        )
    )
    if host is None:
        usage = x509.KeyUsage(
            digital_signature=True,
            content_commitment=False,
            key_encipherment=False,
            data_encipherment=False,
            key_agreement=False,
            key_cert_sign=True,
            crl_sign=True,
            encipher_only=False,
            decipher_only=False,
        )
        builder = builder.add_extension(usage, critical=True)
    else:
        access = x509.AccessDescription(
            AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(ISSUER_ADDRESS)
        )
        names = [x509.DNSName(host), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        builder = (
            builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityInformationAccess([access]), critical=False)
        )
    return Signed(builder.sign(signer, hashes.SHA256()), key)


@contextmanager
def serving(server: Signed, folder: Path) -> Iterator[int]:
    """A TLS server that forgets to send the certificate of its issuer."""
    chain = folder / "server.pem"
    key = server.key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    chain.write_bytes(server.pem + key)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain)
    both = socket.has_dualstack_ipv6()  # Windows tries "localhost" on IPv6 first and waits for an answer
    family = socket.AF_INET6 if both else socket.AF_INET
    with socket.create_server(("", 0), family=family, dualstack_ipv6=both) as listener:
        stopped = threading.Event()

        def answer() -> None:
            while not stopped.is_set():
                try:
                    raw, _ = listener.accept()
                    with raw, context.wrap_socket(raw, server_side=True) as secured:
                        secured.recv(1)
                except OSError:  # a client that refuses the certificate, or the end of the test
                    continue

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        try:
            yield listener.getsockname()[1]
        finally:
            stopped.set()
            listener.close()


@pytest.fixture(scope="module")
def root() -> Signed:
    return sign("Trusted root", None)


@pytest.fixture(scope="module")
def issuer(root: Signed) -> Signed:
    return sign("Intermediate", root)


@pytest.fixture
def roots(root: Signed, tmp_path: Path) -> str:
    path = tmp_path / "roots.pem"
    path.write_bytes(root.pem)
    return str(path)


def connect(context: ssl.SSLContext, port: int) -> None:
    with (
        socket.create_connection(("127.0.0.1", port), timeout=5) as raw,
        context.wrap_socket(raw, server_hostname="localhost"),
    ):
        pass


def test_a_missing_issuer_is_fetched_and_the_connection_is_verified(
    root: Signed, issuer: Signed, roots: str, tmp_path: Path
) -> None:
    asked: list[str] = []

    def download(address: str) -> bytes:
        asked.append(address)
        return issuer.der

    with serving(sign("localhost", issuer, "localhost"), tmp_path) as port:
        with pytest.raises(ssl.SSLCertVerificationError):  # without help the connection fails
            connect(ssl.create_default_context(cafile=roots), port)

        context = context_for("localhost", port, roots, download)

        connect(context, port)
    assert asked == [ISSUER_ADDRESS]
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname


def test_an_issuer_without_a_trusted_root_is_refused(roots: str, tmp_path: Path) -> None:
    """Someone in the middle can name any address. What they serve there must not become trusted."""
    foreign = sign("Intermediate", sign("Trusted root", None))
    with (
        serving(sign("localhost", foreign, "localhost"), tmp_path) as port,
        pytest.raises(ssl.SSLCertVerificationError, match="no trusted chain"),
    ):
        context_for("localhost", port, roots, lambda address: foreign.der)


def test_a_root_that_cannot_be_read_does_not_disturb_the_others(
    issuer: Signed, roots: str, tmp_path: Path
) -> None:
    """certifi's list has such an entry."""
    broken = b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"
    assert [root.subject for root in _certificates(broken + Path(roots).read_bytes())] == [
        root.subject for root in x509.load_pem_x509_certificates(Path(roots).read_bytes())
    ]


def test_a_certificate_for_another_host_is_refused(issuer: Signed, roots: str, tmp_path: Path) -> None:
    with (
        serving(sign("other", issuer, "other.invalid"), tmp_path) as port,
        pytest.raises(ssl.SSLCertVerificationError),
    ):
        context_for("localhost", port, roots, lambda address: issuer.der)


@pytest.fixture
def neighbour() -> Iterator[tuple[str, list[str]]]:
    """A service on this computer whose answers never end, and what it was asked for."""
    asked: list[str] = []

    class Service(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            with suppress(OSError):  # until the other side has had enough
                while True:
                    self.wfile.write(b"x" * 1000)

        def log_message(self, *_: object) -> None: ...

    with HTTPServer(("127.0.0.1", 0), Service) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}/ca.crt", asked
        server.shutdown()


def test_a_certificate_cannot_send_us_to_a_service_in_our_own_network(
    neighbour: tuple[str, list[str]],
) -> None:
    address, asked = neighbour
    for unusual in (address, address.replace("127.0.0.1", "localhost"), "file:///etc/passwd"):
        with pytest.raises(ssl.SSLCertVerificationError, match="unusual address"):
            _download(unusual)
    assert asked == []


def test_an_issuer_that_never_stops_sending_is_cut_off(
    neighbour: tuple[str, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    address, asked = neighbour
    monkeypatch.setattr(tls, "_is_public", lambda host: True)
    start = time.monotonic()
    with pytest.raises(ssl.SSLCertVerificationError, match="does not end"):
        _download(address)
    assert asked == ["/ca.crt"]
    assert time.monotonic() - start < 10, "the size ends it, long before the time does"


def test_a_name_with_one_address_in_our_own_network_is_not_public(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolved(*addresses: str) -> None:
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80)) for address in addresses]
        monkeypatch.setattr(socket, "getaddrinfo", lambda host, port: found)

    resolved("93.184.216.34")
    assert tls._is_public("issuer.invalid")
    resolved("93.184.216.34", "10.0.0.7")
    assert not tls._is_public("issuer.invalid")


def test_the_wrong_file_at_the_named_address_is_refused(issuer: Signed, roots: str, tmp_path: Path) -> None:
    unrelated = sign("Someone else", None)
    with (
        serving(sign("localhost", issuer, "localhost"), tmp_path) as port,
        pytest.raises(ssl.SSLCertVerificationError, match="no trusted chain"),
    ):
        context_for("localhost", port, roots, lambda address: unrelated.der)
