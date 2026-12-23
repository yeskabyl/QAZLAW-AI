"""The reader in a container of its own: ``python -m app.documents.apart /run/reader/socket``.

That container has no network, no keys and none of our data. A hostile file that takes the reader over finds
nothing there and can tell nobody. The worker hands each file over through a socket in a folder that both
containers share: first the kind and a line break, then the file. The answer is the JSON of ``process.py``.
"""

import signal
import socket
import socketserver
import sys
import time
from pathlib import Path

from app.documents.files import FileKind
from app.documents.process import TIME_LIMIT_S, ReadText, answer_to, understood
from app.ports import ReaderUnavailable

_LONGEST_FILE = 51 * 1024 * 1024  # the settings allow uploads of up to 50 MB
_LONGEST_ANSWER = 64 * 1024 * 1024
_PIECE = 64 * 1024
_PATIENCE_S = 15.0  # for everything around the reading itself


def read_apart(address: Path, kind: FileKind, data: bytes) -> ReadText:
    """Raises ``ContractRejected``, or ``ReaderUnavailable`` if there was no answer."""
    if sys.platform == "win32":
        raise ReaderUnavailable("Python has no such sockets on Windows")
    until = time.monotonic() + TIME_LIMIT_S + _PATIENCE_S
    answer = bytearray()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(_PATIENCE_S)
            connection.connect(str(address))
            connection.sendall(kind.encode() + b"\n" + data)
            connection.shutdown(socket.SHUT_WR)
            while True:
                connection.settimeout(max(0.001, until - time.monotonic()))  # for all pieces together
                piece = connection.recv(_PIECE)
                if not piece:
                    break
                answer += piece
                if len(answer) > _LONGEST_ANSWER:
                    raise ReaderUnavailable("the answer does not end")
    except OSError as error:
        raise ReaderUnavailable(type(error).__name__) from error
    if not answer:
        raise ReaderUnavailable("the reader went away")
    return understood(bytes(answer))


class _OneFile(socketserver.StreamRequestHandler):
    timeout = _PATIENCE_S

    def handle(self) -> None:
        kind, _, data = self.rfile.read(_LONGEST_FILE).partition(b"\n")
        if data:  # the health check only connects
            self.wfile.write(answer_to("pdf" if kind == b"pdf" else "docx", data))


def serve(address: Path) -> None:
    if sys.platform == "win32":
        raise SystemExit("Python has no such sockets on Windows. The worker reads files itself there.")
    address.unlink(missing_ok=True)  # left by a container that was stopped
    with socketserver.ThreadingUnixStreamServer(str(address), _OneFile) as server:
        server.daemon_threads = True
        server.serve_forever()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # nobody else does it for the first process
    serve(Path(sys.argv[1]))
