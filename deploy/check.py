"""Tries the whole deployment on this computer, from the first start to a backup that is brought back.

    python deploy/check.py

Everything runs under the name "qazlaw-check" with volumes of its own, which are removed in the end. An
installation that runs beside it is not touched. Needs Docker, the ports 8080 and 8443, and a few minutes.
"""

import json
import os
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Mapping
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from typing import Any

ROOT = Path(__file__).parents[1]
HTTP, HTTPS = 8080, 8443
SOMEBODY = "somebody@example.com"
PASSWORD = token_urlsafe(16)
CLAUSE = "The supplier delivers the invented goods within ten days."
KEY_FILE = "/run/qazlaw/qazlaw_encryption_key"

started = time.monotonic()


def expect(is_so: bool, sentence: str, seen: object = "") -> None:
    if not is_so:
        raise SystemExit(f"FAILED: {sentence}\n{seen}")
    print(f"{time.monotonic() - started:5.0f} s  {sentence}", flush=True)


class Platform:
    """Runs Docker Compose as docs/deployment.md describes it, only with another name and other ports."""

    def __init__(self, backups: str) -> None:
        self._environment = os.environ | {
            "COMPOSE_PROJECT_NAME": "qazlaw-check",
            "COMPOSE_FILE": os.pathsep.join(("docker-compose.yml", "docker-compose.server.yml")),
            "COMPOSE_DISABLE_ENV_FILE": "1",  # nothing of a real installation, above all not its API key
            "ANTHROPIC_API_KEY": "",
            "QAZLAW_DOMAIN": "localhost",
            "QAZLAW_HTTP_PORT": str(HTTP),
            "QAZLAW_HTTPS_PORT": str(HTTPS),
            "QAZLAW_BACKUP_DIR": backups,
            "QAZLAW_LAW_REFRESH_HOURS": "0",  # do not bother the source of the legislation
        }

    def compose(self, *words: str, typed: str = "", must_fail: bool = False) -> str:
        """What the command printed. For one that must fail, that includes its error."""
        done = subprocess.run(
            ["docker", "compose", *words],
            cwd=ROOT,
            env=self._environment,
            input=typed.encode(),  # as bytes, because Windows would change the ends of the lines
            capture_output=True,
            check=False,
        )
        printed, errors = done.stdout.decode(), done.stderr.decode()
        if (done.returncode != 0) != must_fail:
            raise SystemExit(f"FAILED: docker compose {' '.join(words)}\n{printed}{errors}")
        return printed + (errors if must_fail else "")

    def run(self, service: str, *words: str, typed: str = "", must_fail: bool = False) -> str:
        return self.compose("run", "--rm", "-T", service, *words, typed=typed, must_fail=must_fail)

    def cli(self, *words: str, typed: str = "") -> str:
        return self.run("worker", "python", "-m", "app.cli", *words, typed=typed)


def connect() -> HTTPSConnection:
    trusting = ssl.create_default_context()
    trusting.check_hostname, trusting.verify_mode = False, ssl.CERT_NONE  # it is our own certificate
    return HTTPSConnection("localhost", HTTPS, context=trusting, timeout=60)


class Visitor:
    """Sends what a browser would send: the cookie of the session, and the token of the page."""

    def __init__(self) -> None:
        self._headers: dict[str, str] = {}

    def ask(self, method: str, path: str, body: Any = None) -> HTTPResponse:
        connection = connect()
        headers = {"Content-Type": "application/json"} | self._headers
        if isinstance(body, bytes):
            headers["Content-Type"] = "multipart/form-data; boundary=here"
        elif body is not None:
            body = json.dumps(body)
        connection.request(method, path, body, headers)
        return connection.getresponse()

    def json(self, method: str, path: str, body: Any = None) -> Any:
        answer = self.ask(method, f"/api/v1/{path}", body)
        text = answer.read()
        if answer.status >= 300:
            raise SystemExit(f"FAILED: {method} {path}: {answer.status} {text!r}")
        return json.loads(text)

    def sign_in(self, email: str = SOMEBODY, password: str = PASSWORD) -> tuple[int, bytes]:
        answer = self.ask("POST", "/api/v1/auth/login", {"email": email, "password": password})
        text = answer.read()
        if answer.status == 200:
            cookie = answer.headers["Set-Cookie"].split(";")[0]
            self._headers = {"Cookie": cookie, "X-CSRF-Token": json.loads(text)["csrf_token"]}
        return answer.status, text

    def upload(self, name: str, file: bytes) -> str:
        """Has a contract reviewed and returns the ID of the task."""
        head = f'--here\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'
        contract = self.json("POST", "documents/upload", head.encode() + file + b"\r\n--here--\r\n")
        asked = {"reply_language": "eng"}
        task = self.json("POST", f"documents/{contract['document_id']}/analyze", asked)
        return str(task["task_id"])

    def clauses(self, task_id: str) -> str:
        """Follows the live progress to the end and returns the clauses in the report."""
        news = [
            json.loads(line.removeprefix(b"data: "))
            for line in self.ask("GET", f"/api/v1/tasks/{task_id}/events")
            if line.startswith(b"data: ")
        ]  # until the server says that nothing more will come
        return json.dumps(self.json("GET", f"reports/{news[-2]['report_id']}")["clauses"])


def word(text: str) -> bytes:
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    office = "http://schemas.openxmlformats.org"
    files = {
        "[Content_Types].xml": f'<Types xmlns="{office}/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{kind}"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{office}/package/2006/relationships"><Relationship Id="r1" '
        f'Type="{office}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>",
        "word/document.xml": f'<w:document xmlns:w="{office}/wordprocessingml/2006/main"><w:body><w:p><w:r>'
        f"<w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
    }
    packed = BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return packed.getvalue()


def pdf(text: str) -> bytes:
    page = f"BT /F1 11 Tf 60 780 Td ({text}) Tj ET"
    objects = (
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        f"<</Length {len(page)}>>stream\n{page}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    )
    made, places = "%PDF-1.4\n", []
    for number, item in enumerate(objects, start=1):
        places.append(len(made))
        made += f"{number} 0 obj{item}endobj\n"
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    end = f"trailer<</Size 6/Root 1 0 R>>\nstartxref\n{len(made)}\n%%EOF"
    return f"{made}xref\n0 6\n0000000000 65535 f \n{table}{end}".encode()


def look_from_outside(platform: Platform) -> None:
    plain = HTTPConnection("localhost", HTTP, timeout=30)
    plain.request("GET", "/")
    answer = plain.getresponse()
    goes_to = answer.headers.get("Location", "")
    expect(answer.status in (301, 308) and goes_to.startswith("https://"), "HTTP leads to HTTPS", goes_to)
    page = Visitor().ask("GET", "/")
    expect(page.status == 200 and b"QAZLAW AI" in page.read(), "the page opens over HTTPS")
    expect("max-age=" in page.headers.get("Strict-Transport-Security", ""), "browsers stay on HTTPS")
    expect(Visitor().ask("GET", "/api/docs").status == 404, "the description of the API is closed")
    services: list[Mapping[str, Any]] = [
        json.loads(line) for line in platform.compose("ps", "--format", "json").splitlines()
    ]
    ports = {port["PublishedPort"] for service in services for port in service["Publishers"] or ()} - {0}
    expect(ports == {HTTP, HTTPS}, "no other port is open", ports)


def review_contracts(platform: Platform, user: Visitor) -> int:
    """Returns how many."""
    files = {"contract.docx": word(CLAUSE), "contract.pdf": pdf(CLAUSE)}
    for name, file in files.items():
        clauses = user.clauses(user.upload(name, file))
        expect(CLAUSE in clauses, f"{name} has been read, and the progress was live", clauses)

    platform.compose("stop", "reader")
    task_id = user.upload("contract.docx", files["contract.docx"])
    time.sleep(5)  # reading takes one
    status = user.json("GET", f"tasks/{task_id}")["status"]
    expect(status == "running", "the worker does not read a contract itself, it waits for the reader", status)
    platform.compose("start", "reader")
    clauses = user.clauses(task_id)
    expect(CLAUSE in clauses, "the reader is back, and the contract has been read", clauses)
    return len(files) + 1


def try_too_much() -> None:
    """The limits of the proxy. They count network addresses, the platform itself counts users."""
    answers = [Visitor().sign_in(f"nobody-{number}@example.com", "wrong") for number in range(12)]
    refused = [text for status, text in answers if status == 429]
    expect(bool(refused) and b"{" not in refused[0], "one address cannot try many passwords", answers)

    slow = [connect() for _ in range(100)]
    for connection in slow:
        connection.putrequest("POST", "/api/v1/chat")
        connection.putheader("Content-Length", "5")
        connection.endheaders()  # the five bytes never come
    time.sleep(1)  # until the proxy has counted them all
    status = Visitor().ask("GET", "/api/v1/status").status
    expect(status == 429, "one address cannot keep more than 100 requests open", status)
    for connection in slow:
        connection.close()

    quick, seen = connect(), set()
    for _ in range(600):
        quick.request("GET", "/health/live")
        answer = quick.getresponse()
        answer.read()
        seen.add(answer.status)
    expect(seen == {200, 429}, "one address cannot send requests without a pause", seen)


def save(platform: Platform, backups: Path) -> str:
    """Returns the name of the backup. Two old folders lie there already, and only one of them is a backup."""
    old, other = backups / "2020-01-01T00-00-00Z", backups / "2020 holiday"
    for folder in (old, other):
        folder.mkdir()
        os.utime(folder, (0, 0))
    platform.run("backup")
    name = platform.run("backup", "list").strip()
    expect(name.startswith("20") and "\n" not in name, f"there is a backup: {name}", name)
    expect(not old.exists() and other.exists(), "the old backup is gone, and nothing else")
    return name


def check(platform: Platform, backups: Path) -> None:
    platform.compose("up", "-d", "--build", "--wait")
    expect(True, "the platform has started")
    look_from_outside(platform)

    platform.cli("add-user", SOMEBODY, typed=f"{PASSWORD}\n{PASSWORD}\n")
    user = Visitor()
    expect(user.sign_in()[0] == 200, "a user that the administrator has created can sign in")
    contracts = review_contracts(platform, user)
    try_too_much()

    name = save(platform, backups)
    key = platform.run("secrets", "cat", KEY_FILE)
    platform.compose("down", "--volumes")
    expect(True, "everything is lost except the backup and the key")

    spoil = 'cp -r "/backups/$0" /backups/spoiled && echo >> /backups/spoiled/contracts.tar'
    platform.compose("run", "--rm", "-T", "--entrypoint", "bash", "backup", "-c", spoil, name)
    refused = platform.run("backup", "restore", "spoiled", must_fail=True)
    expect("damaged" in refused, "a damaged backup is not brought back", refused)
    refused = platform.run("backup", "restore", name, must_fail=True)
    expect("another encryption key" in refused, "nothing is brought back under another key", refused)
    platform.compose("down", "--volumes")
    platform.run("secrets", "python", "-m", "app.core.init_secrets", "/run/qazlaw", "--old-key", typed=key)
    platform.run("backup", "restore", name)
    platform.compose("up", "-d", "--wait")
    expect(True, "the backup is back, and the platform has started with it")

    user = Visitor()
    expect(user.sign_in()[0] == 200, "the user can sign in with the old password")
    old = user.json("GET", "tasks")
    expect(len(old) == contracts, "all tasks are there", old)
    opened = platform.cli("check-contracts")
    expect(f"{contracts} of {contracts}" in opened, "all contracts can be opened", opened)
    refused = platform.run("backup", "restore", name, must_fail=True)
    expect("is running" in refused, "nothing is brought back while the platform runs", refused)
    platform.compose("stop", "api", "worker")
    refused = platform.run("backup", "restore", name, must_fail=True)
    expect("has users" in refused, "nothing is brought back over the data of users", refused)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="qazlaw-check-") as backups:
        platform = Platform(backups)
        try:
            check(platform, Path(backups))
        except BaseException:
            print(platform.compose("logs", "--no-color", "--tail", "40"), file=sys.stderr)
            raise
        finally:
            # A container wrote the backups, so on Linux they belong to root. A container has to delete them.
            empty = ("--entrypoint", "find", "backup", "/backups", "-mindepth", "1", "-delete")
            platform.compose("run", "--rm", "-T", "--no-deps", *empty)
            platform.compose("down", "--volumes", "--remove-orphans")
    print("Everything works.")


if __name__ == "__main__":
    main()
